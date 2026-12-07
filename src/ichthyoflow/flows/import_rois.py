"""Import an FFID's validated ROIs from the interim catalogue (VAST ``rois.csv``), then
stage their chips and render ``fullframe_annotated``.

The interim catalogue already numbers its ROIs (roiids are stable, gaps and
all), so this import keeps those numbers rather than renumbering. Each row
becomes a human ``roi_state`` (action ``created``, mark allocated by ``ichthyolith-db``).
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
from prefect.runtime import flow_run, task_run
from pydantic import BaseModel

from ichthyoflow.core import keys
from ichthyoflow.core.annotated import AnnotatedRoi, render_annotated
from ichthyoflow.core.geometry import canonical_crop_avg10
from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.core.keys import roi_number
from ichthyoflow.ops.staging import materialize
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiStateRecord,
    RoiStateRef,
    S3ObjectRef,
)
from ichthyoflow.schemas.ingestion import RoiClass
from ichthyoflow.schemas.staging import (
    MaterializeRequest,
    MaterializeResult,
    StagedProduct,
    StagingRecipe,
)
from ichthyoflow.settings import Settings
from ichthyoflow.stores.catalogue import get_geometry, require_fullframe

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
    return [
        CatalogueRoi(
            roiid=r["roiid"],
            objid=r["objid"],
            roi_class=RoiClass(r["class_label"]),
            bbox=BoundingBox(x1=int(r["x1"]), y1=int(r["y1"]), x2=int(r["x2"]), y2=int(r["y2"])),
        )
        for r in rows
    ]


def _rois_digest(rois: list[CatalogueRoi]) -> str:
    """Canonical SHA-256 of the ROI rows being imported for one FFID."""
    h = hashlib.sha256()
    for r in sorted(rois, key=lambda item: (item.roiid, item.objid)):
        h.update(
            f"{r.roiid}|{r.objid}|{r.roi_class.value}|"
            f"{r.bbox.x1},{r.bbox.y1},{r.bbox.x2},{r.bbox.y2}\n".encode("utf-8")
        )
    return h.hexdigest()


@task
def commit_catalogue_rois(
    ffid: str, rois: list[CatalogueRoi], source_sha256: str
) -> list[RoiStateRef]:
    """Append one human ``roi_state`` per catalogue ROI through ``ichthyolith-db``."""
    logger = get_run_logger()
    parse_ffid(ffid)
    settings = Settings.from_env()
    ledger = settings.ops_ledger()
    rois_sha256 = _rois_digest(rois)
    op = ledger.begin_operation(
        f"{OP_KIND}:{ffid}",
        kind=OP_KIND,
        target=ffid,
        detail={
            "revision_prefix": f"import-{uuid.uuid4().hex[:8]}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "source_sha256": source_sha256,
            "rois_sha256": rois_sha256,
            "prefect_flow_run_id": flow_run.id,
            "prefect_task_run_id": task_run.id,
        },
    )
    try:
        recorded_rois_sha = op.detail.get("rois_sha256")
        if recorded_rois_sha is not None and recorded_rois_sha != rois_sha256:
            raise RuntimeError(
                f"{ffid}: import source ROI rows changed since initial import "
                f"(recorded {recorded_rois_sha[:12]}, got {rois_sha256[:12]}); "
                "refusing to reuse revision_ids — use a review/correction flow instead"
            )
        if recorded_rois_sha is None and op.detail.get("source_sha256") != source_sha256:
            raise RuntimeError(
                f"{ffid}: import source checksum changed since initial import; "
                "refusing to reuse revision_ids — use a review/correction flow instead"
            )

        prefix = op.detail["revision_prefix"]
        recorded_at = datetime.fromisoformat(op.detail["recorded_at"])
        stored_flow_run_id = op.detail.get("prefect_flow_run_id")
        stored_task_run_id = op.detail.get("prefect_task_run_id")

        with settings.catalogue_client() as client:
            ff = require_fullframe(client, ffid)

            # guard: the FFID must hold nothing but this import's states, and numbers stay unique in the ssid
            ours = {f"{prefix}-{roi_number(r.roiid):05d}" for r in rois}
            foreign = [
                r
                for r in client.index_rows(RecordType.ROI_STATE, ffid=ffid)
                if r.revision_id not in ours
            ]
            if foreign:
                raise RuntimeError(
                    f"{ffid} already has {len(foreign)} ROI states from elsewhere; use a review import"
                )
            elsewhere = {
                roi_number(r.roiid)
                for r in client.index_rows(RecordType.ROI_STATE, ssid=ff.ssid)
                if r.roiid and r.ffid != ffid
            }
            clash = sorted(elsewhere & {roi_number(r.roiid) for r in rois})
            if clash:
                raise RuntimeError(
                    f"ROI numbers {clash} are already used on another FFID of {ff.ssid}"
                )

            payloads = [
                RoiStateRecord(
                    identity=CatalogueIdentity(
                        site=ff.site, ssid=ff.ssid, ffid=ffid, roiid=r.roiid, objid=r.objid
                    ),
                    roi_revision_id=f"{prefix}-{roi_number(r.roiid):05d}",
                    action=CatalogueAction.CREATED,
                    roi_class=r.roi_class,
                    bbox=r.bbox,
                    provenance=ProcessingProvenance(
                        producer_kind=ProducerKind.HUMAN,
                        producer_id=PRODUCER,
                        revision_id=f"{prefix}-{roi_number(r.roiid):05d}",
                        batch_id=prefix,
                        recorded_at=recorded_at,
                        prefect_flow_run_id=stored_flow_run_id,
                        prefect_task_run_id=stored_task_run_id,
                    ),
                )
                for r in rois
            ]
            allocated = client.write_roi_states(payloads)
            mark_by_rev = {item.revision_id: int(item.mark or 0) for item in allocated}

        ledger.complete_operation(op.op_id)
    except BaseException as error:
        ledger.fail_operation(op.op_id, repr(error)[:500])
        raise

    logger.info(
        "%s: %d ROI states (numbers %s)",
        ffid,
        len(payloads),
        ",".join(str(roi_number(r.roiid)) for r in rois),
    )
    return [
        RoiStateRef(
            identity=p.identity,
            roi_revision_id=p.roi_revision_id or p.provenance.revision_id,
            roi_mark=mark_by_rev[p.roi_revision_id or p.provenance.revision_id],
            bbox=p.bbox,  # type: ignore[arg-type]
        )
        for p in payloads
    ]


@task(retries=2, retry_delay_seconds=5)
def materialize_chips(refs: list[RoiStateRef]) -> MaterializeResult:
    settings = Settings.from_env()
    with settings.catalogue_client() as client:
        result = materialize(
            MaterializeRequest(
                recipes=[StagingRecipe(roi=r, product=StagedProduct.CHIP) for r in refs]
            ),
            settings.store(),
            client,
        )
    n = sum(p.rendered for p in result.products)
    get_run_logger().info("staged chips: %d rendered, %d reused", n, len(result.products) - n)
    return result


@task(retries=2, retry_delay_seconds=5)
def render_annotated_task(ffid: str) -> S3ObjectRef:
    """Draw the FFID's current ROIs and drafts (and current masks) from ``ichthyolith-db``."""
    parse_ffid(ffid)
    settings = Settings.from_env()
    store = settings.store()
    rois: list[AnnotatedRoi] = []
    with settings.catalogue_client() as client:
        ff = require_fullframe(client, ffid)
        for entity, row in client.current_roi_states(ffid).items():
            if row.action in (CatalogueAction.DELETED.value, CatalogueAction.RETIRED.value):
                continue
            if row.x1 is None or row.y1 is None or row.x2 is None or row.y2 is None:
                continue
            tight = BoundingBox(x1=row.x1, y1=row.y1, x2=row.x2, y2=row.y2)
            mask = mask_box = None
            for mrow in client.current_mask_states(entity)[:1]:
                geom = get_geometry(client, mrow.mask_sha256)
                if geom is not None:
                    mask, mask_box = geom.decode(), geom.mbox
            number = roi_number(entity) if row.roiid else None  # drafts are labelled DRAFT
            rois.append(
                AnnotatedRoi(
                    number=number,
                    roi_class=row.roi_class,
                    tight=tight,
                    canonical=canonical_crop_avg10(tight, ff.width, ff.height),
                    mask=mask,
                    mask_box=mask_box,
                )
            )
    key = keys.fullframe_annotated(ff.site, ffid)
    with tempfile.TemporaryDirectory() as tmp:
        src = store.get_file(ff.ff_key, Path(tmp) / "fullres.png")
        out = Path(tmp) / "annotated.jpg"
        size = render_annotated(src, rois, out)
        result = store.put_replaceable_file(key, out, content_type="image/jpeg")
    get_run_logger().info(
        "%s: %d ROIs, %d drafts, %d with masks, %dx%d",
        key,
        sum(r.number is not None for r in rois),
        sum(r.number is None for r in rois),
        sum(r.mask is not None for r in rois),
        *size,
    )
    return S3ObjectRef(
        bucket=store.bucket, key=key, checksum_sha256=result.sha256, media_type="image/jpeg"
    )


@flow(name="render-fullframe-annotated")
def render_fullframe_annotated(ffid: str) -> S3ObjectRef:
    """Redraw ``fullframe_annotated`` from the catalogue (also run as a subflow after ROI or mask changes)."""
    parse_ffid(ffid)
    return render_annotated_task(ffid)


@flow(name="import-catalogue-rois")
def import_catalogue_rois(ffid: str, rois_csv: Path) -> MaterializeResult:
    parse_ffid(ffid)
    rois = read_catalogue_rois(rois_csv, ffid)
    if not rois:
        raise ValueError(f"{rois_csv} has no ROIs for {ffid}")
    source_sha = hashlib.sha256(rois_csv.read_bytes()).hexdigest()
    refs = commit_catalogue_rois(ffid, rois, source_sha)
    chips = materialize_chips.submit(refs)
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
