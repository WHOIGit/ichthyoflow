"""Import an FFID's validated ROIs from the interim catalogue (VAST `rois.csv`), then
stage their chips and render `fullframe_annotated`.

The interim catalogue already numbers its ROIs (roiids are stable, gaps and
all), so this import keeps those numbers rather than renumbering. Each row
becomes a human `roi_state` (action `created`, mark 0). This is also the
backfill path for the rest of the interim catalogue (design.md, Migration Plan).

    python -m ichthyoflow.flows.import_rois 137__ODP-1260__B_17R_7W_131-132cm__N1of1_Z200 \\
        [--rois-csv data/vast_snapshot/rois.csv]

The FFID must already be ingested (`ichthyoflow.flows.ingest_fullframe`).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from prefect import flow, get_run_logger, task
from pydantic import BaseModel

from ichthyoflow.core import keys
from ichthyoflow.core.annotated import AnnotatedRoi, render_annotated
from ichthyoflow.core.geometry import canonical_crop_avg10
from ichthyoflow.core.keys import roi_number
from ichthyoflow.ops.staging import materialize
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiStateRef,
    S3ObjectRef,
)
from ichthyoflow.schemas.ingestion import RoiClass, RoiRevisionInput
from ichthyoflow.schemas.staging import MaterializeRequest, MaterializeResult, StagedProduct, StagingRecipe
from ichthyoflow.settings import Settings

OP_KIND = "import_catalogue_rois"
PRODUCER = "interim-rois-csv"


class CatalogueRoi(BaseModel):
    roiid: str
    objid: str
    roi_class: RoiClass
    bbox: BoundingBox


def read_catalogue_rois(rois_csv: Path, ffid: str) -> list[CatalogueRoi]:
    with open(rois_csv, newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r["ffid"] == ffid]
    return [CatalogueRoi(roiid=r["roiid"], objid=r["objid"], roi_class=RoiClass(r["class_label"]),
                         bbox=BoundingBox(x1=int(r["x1"]), y1=int(r["y1"]), x2=int(r["x2"]), y2=int(r["y2"])))
            for r in rows]


@task
def commit_catalogue_rois(ffid: str, rois: list[CatalogueRoi], source_sha256: str) -> list[RoiStateRef]:
    """Append one human roi_state per catalogue ROI (one batched write), register ROI images."""
    logger = get_run_logger()
    settings = Settings.from_env()
    registry, catalogue = settings.registry(), settings.catalogue()
    ff = registry.require_fullframe(ffid)
    site = registry.site_of(ff.ssid)
    op = registry.begin_operation(
        f"{OP_KIND}:{ffid}", kind=OP_KIND, target=ffid,
        detail={"revision_prefix": f"import-{uuid.uuid4().hex[:8]}",
                "recorded_at": datetime.now(timezone.utc).isoformat(), "source_sha256": source_sha256},
    )
    prefix, recorded_at = op.detail["revision_prefix"], datetime.fromisoformat(op.detail["recorded_at"])

    # guard: the FFID must hold nothing but this import's states, and numbers stay unique in the ssid
    ours = {f"{prefix}-{roi_number(r.roiid):05d}" for r in rois}
    foreign = [r for r in catalogue.index_rows(RecordType.ROI_STATE, ffid=ffid) if r["revision_id"] not in ours]
    if foreign:
        raise RuntimeError(f"{ffid} already has {len(foreign)} ROI states from elsewhere; use a review import")
    elsewhere = {roi_number(r["roiid"]) for r in catalogue.index_rows(RecordType.ROI_STATE, ssid=ff.ssid)
                 if r["roiid"] and r["ffid"] != ffid}
    clash = sorted(elsewhere & {roi_number(r.roiid) for r in rois})
    if clash:
        raise RuntimeError(f"ROI numbers {clash} are already used on another FFID of {ff.ssid}")

    payloads = [RoiRevisionInput(
        identity=CatalogueIdentity(site=site, ssid=ff.ssid, ffid=ffid, roiid=r.roiid, objid=r.objid),
        roi_mark=0, roi_revision_id=f"{prefix}-{roi_number(r.roiid):05d}", action=CatalogueAction.CREATED,
        roi_class=r.roi_class, bbox=r.bbox,
        provenance=ProcessingProvenance(producer_kind=ProducerKind.HUMAN, producer_id=PRODUCER,
                                        revision_id=f"{prefix}-{roi_number(r.roiid):05d}", recorded_at=recorded_at),
    ) for r in rois]
    catalogue.append_many(RecordType.ROI_STATE, payloads)  # retry-safe: identical payloads collapse on read
    new_images = catalogue.register_roi_images(r.roiid for r in rois)
    registry.complete_operation(op.op_id)
    logger.info("%s: %d ROI states (numbers %s), %d new ROI image records", ffid, len(payloads),
                ",".join(str(roi_number(r.roiid)) for r in rois), new_images)
    return [RoiStateRef(identity=p.identity, roi_revision_id=p.roi_revision_id, roi_mark=p.roi_mark, bbox=p.bbox)
            for p in payloads]


@task(retries=2, retry_delay_seconds=5)
def materialize_chips(refs: list[RoiStateRef]) -> MaterializeResult:
    settings = Settings.from_env()
    result = materialize(MaterializeRequest(recipes=[StagingRecipe(roi=r, product=StagedProduct.CHIP) for r in refs]),
                         settings.store(), settings.registry())
    n = sum(p.rendered for p in result.products)
    get_run_logger().info("staged chips: %d rendered, %d reused", n, len(result.products) - n)
    return result


@task(retries=2, retry_delay_seconds=5)
def render_annotated_task(ffid: str) -> S3ObjectRef:
    """Draw the FFID's current ROIs and drafts (and current masks) from the catalogue."""
    settings = Settings.from_env()
    registry, catalogue, store = settings.registry(), settings.catalogue(), settings.store()
    ff = registry.require_fullframe(ffid)
    rois = []
    for entity, row in catalogue.current_roi_states(ffid).items():
        if row["action"] == CatalogueAction.DELETED.value:
            continue  # deleted ROIs are not drawn
        tight = BoundingBox(x1=row["x1"], y1=row["y1"], x2=row["x2"], y2=row["y2"])
        mask = mask_box = None
        for mrow in catalogue.current_mask_states(entity)[:1]:
            geom = catalogue.geometry(mrow["mask_sha256"])
            if geom is not None:
                mask, mask_box = geom.decode(), geom.mbox
        number = roi_number(entity) if row["roiid"] else None  # drafts are labelled DRAFT
        rois.append(AnnotatedRoi(number=number, roi_class=row["roi_class"], tight=tight,
                                 canonical=canonical_crop_avg10(tight, ff.width, ff.height),
                                 mask=mask, mask_box=mask_box))
    key = keys.fullframe_annotated(registry.site_of(ff.ssid), ffid)
    with tempfile.TemporaryDirectory() as tmp:
        src = store.get_file(ff.ff_key, Path(tmp) / "fullres.png")
        out = Path(tmp) / "annotated.jpg"
        size = render_annotated(src, rois, out)
        # replaceable: annotated renders change whenever ROIs or masks change
        result = store.put_replaceable_file(key, out, content_type="image/jpeg")
    get_run_logger().info("%s: %d ROIs, %d drafts, %d with masks, %dx%d", key,
                          sum(r.number is not None for r in rois), sum(r.number is None for r in rois),
                          sum(r.mask is not None for r in rois), *size)
    return S3ObjectRef(bucket=store.bucket, key=key, checksum_sha256=result.sha256, media_type="image/jpeg")


@flow(name="render-fullframe-annotated")
def render_fullframe_annotated(ffid: str) -> S3ObjectRef:
    """Redraw `fullframe_annotated` from the catalogue (also run as a subflow after ROI or mask changes)."""
    return render_annotated_task(ffid)


@flow(name="import-catalogue-rois")
def import_catalogue_rois(ffid: str, rois_csv: Path) -> MaterializeResult:
    rois = read_catalogue_rois(rois_csv, ffid)
    if not rois:
        raise ValueError(f"{rois_csv} has no ROIs for {ffid}")
    source_sha = hashlib.sha256(rois_csv.read_bytes()).hexdigest()
    refs = commit_catalogue_rois(ffid, rois, source_sha)
    chips = materialize_chips.submit(refs)  # runs alongside the annotated render below
    render_fullframe_annotated(ffid)
    return chips.result()


def main() -> None:
    parser = argparse.ArgumentParser(description="Import an FFID's ROIs from the interim rois.csv.")
    parser.add_argument("ffid")
    parser.add_argument("--rois-csv", type=Path, default=Path("data/vast_snapshot/rois.csv"))
    args = parser.parse_args()
    result = import_catalogue_rois(args.ffid, args.rois_csv.resolve())
    for p in result.products:
        print(f"{'rendered' if p.rendered else 'reused  '}  {p.object.key}")


if __name__ == "__main__":
    main()
