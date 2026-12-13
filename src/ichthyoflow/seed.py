"""Idempotent development stack seeder (``python -m ichthyoflow.seed``, tasks 1.5 & 1.5a).

Reads the development fixture manifest (``dev_fixtures.yaml``) and loads it into a
running development stack via ``IchthyolithImprovClient`` and ``ObjectStore``:
- ``delivery: inbox`` entries have their raw image (and optional height export)
  uploaded into ``ichthyoflow_inbox/`` (skipping if already present in inbox or
  already ingested into ``ichthyoflow_inbox_done/``).
- ``delivery: ingest`` entries are converted/uploaded to ``fullframe_fullres/``,
  ``fullframe_labelstudio/``, and optional ``fullframe_heightmaps/``, registered
  in ``ichthyolith-db``, and seeded with their existing ROI states (using fixed
  deterministic ``revision_id``s so a second run adds nothing).
"""

from __future__ import annotations

import argparse
import csv
import importlib.resources
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from botocore.exceptions import ClientError
from ichthyolith_db.records import normalize_pixel_size_y
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ichthyoflow.core import keys
from ichthyoflow.core.fullframe import (
    image_size,
    write_fullres_png,
    write_heightmap_npz,
    write_labelstudio_webp,
)
from ichthyoflow.core.ids import parse_ffid, roi_number
from ichthyoflow.core.numbering import build_token_roi_records
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    FullframeRegistration,
    ModelRegistration,
    ModelTask,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiClass,
    RoiStateRecord,
)
from ichthyoflow.settings import Settings
from ichthyoflow.stores.s3 import ObjectStore, PutOutcome, sha256_file

SEED_PRODUCER_ID = "ichthyoflow-seed-dev"


class FixtureCategory(StrEnum):
    VERIFIED_ROIS = "verified_rois"
    AUTOMORPH_ROIS = "automorph_rois"
    NO_ROIS = "no_rois"


class FixtureDelivery(StrEnum):
    INGEST = "ingest"
    INBOX = "inbox"


class InlineRoiSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    roiid: str
    objid: str
    roi_class: RoiClass
    bbox: BoundingBox


class FixtureEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    ffid: str
    category: FixtureCategory
    delivery: FixtureDelivery = FixtureDelivery.INGEST
    instrument_id: str = "whoi_keyence"
    acquired_at: datetime = Field(default_factory=lambda: datetime(2025, 6, 1, tzinfo=timezone.utc))
    pixel_size_um: float | None = Field(default=None, gt=0)
    pixel_size_y_um: float | None = Field(default=None, gt=0)
    slide_id: str | None = None
    source_image: str
    source_heightmap: str | None = None
    inbox_image_name: str | None = None
    inbox_heightmap_name: str | None = None
    ff_original_file: str | None = None
    import_rois: bool = False
    token_roi_number: int | None = Field(default=None, ge=1)
    inline_rois: list[InlineRoiSpec] = Field(default_factory=list)
    optional: bool = False
    notes: str | None = None

    @field_validator("ffid")
    @classmethod
    def _validate_ffid(cls, value: str) -> str:
        parse_ffid(value)
        return value

    @model_validator(mode="after")
    def _validate_pixel_size(self) -> "FixtureEntry":
        norm_y = normalize_pixel_size_y(self.pixel_size_um, self.pixel_size_y_um)
        if norm_y != self.pixel_size_y_um:
            object.__setattr__(self, "pixel_size_y_um", norm_y)
        return self


class ModelFixtureEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    source_path: str
    task: ModelTask
    framework: str
    optional: bool = True
    notes: str | None = None


class FixtureManifest(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: int = 1
    default_instrument_id: str = "whoi_keyence"
    fixtures: list[FixtureEntry] = Field(min_length=1)
    models: list[ModelFixtureEntry] = Field(default_factory=list)

    def categories_present(self) -> set[FixtureCategory]:
        return {entry.category for entry in self.fixtures}

    def deliveries_present(self) -> set[FixtureDelivery]:
        return {entry.delivery for entry in self.fixtures}


@dataclass
class SeedReport:
    inbox_uploaded: list[str] = field(default_factory=list)
    inbox_skipped: list[str] = field(default_factory=list)
    fullframes_registered: list[str] = field(default_factory=list)
    fullframes_skipped: list[str] = field(default_factory=list)
    models_registered: list[str] = field(default_factory=list)
    models_skipped: list[str] = field(default_factory=list)
    s3_objects_written: int = 0
    roi_states_written: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "inbox_uploaded": self.inbox_uploaded,
            "inbox_skipped": self.inbox_skipped,
            "fullframes_registered": self.fullframes_registered,
            "fullframes_skipped": self.fullframes_skipped,
            "models_registered": self.models_registered,
            "models_skipped": self.models_skipped,
            "s3_objects_written": self.s3_objects_written,
            "roi_states_written": self.roi_states_written,
        }


def default_manifest_path() -> Path:
    """Return the path to the bundled ``dev_fixtures.yaml`` manifest."""
    ref = importlib.resources.files("ichthyoflow.fixtures").joinpath("dev_fixtures.yaml")
    return Path(str(ref))


def load_manifest(path: str | Path | None = None) -> FixtureManifest:
    """Load and validate a fixture manifest YAML file."""
    target = default_manifest_path() if path is None else Path(path)
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    return FixtureManifest.model_validate(data)


def resolve_source_path(
    source_dir: Path,
    relative_hint: str,
    *,
    ffid: str,
    site: str,
    original_file: str | None = None,
    is_heightmap: bool = False,
) -> Path | None:
    """Locate a fixture file under ``source_dir`` using standard candidate locations."""
    hint_path = Path(relative_hint)
    candidates: list[Path] = [
        source_dir / hint_path,
        source_dir / hint_path.name,
        source_dir / site / hint_path.name,
    ]
    if is_heightmap:
        candidates.extend(
            [
                source_dir / "heightmaps" / hint_path.name,
                source_dir / "fullframe_heightmaps" / site / f"{ffid}.heightmap.npz",
                source_dir / f"{ffid}.heightmap.npz",
                source_dir / f"{ffid}.csv",
                source_dir / f"{ffid}.npy",
            ]
        )
    else:
        candidates.extend(
            [
                source_dir / "images" / hint_path.name,
                source_dir / "fullframe_fullres" / site / f"{ffid}.png",
                source_dir / f"{ffid}.png",
                source_dir / f"{ffid}.tif",
                source_dir / f"{ffid}.tiff",
            ]
        )
        if original_file:
            candidates.append(source_dir / original_file)

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _ensure_bucket(store: ObjectStore) -> None:
    try:
        store.client.head_bucket(Bucket=store.bucket)
    except ClientError:
        store.client.create_bucket(Bucket=store.bucket)


def _read_rois_for_ffid(rois_csv: Path, ffid: str) -> list[InlineRoiSpec]:
    with rois_csv.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["ffid"] == ffid]
    return [
        InlineRoiSpec(
            roiid=r["roiid"],
            objid=r["objid"],
            roi_class=RoiClass(r["class_label"]),
            bbox=BoundingBox(x1=int(r["x1"]), y1=int(r["y1"]), x2=int(r["x2"]), y2=int(r["y2"])),
        )
        for r in rows
    ]


def _seed_inbox_entry(
    entry: FixtureEntry,
    *,
    source_dir: Path,
    bucket: ObjectStore,
    inbox_prefix: str,
    done_prefix: str,
    report: SeedReport,
) -> None:
    parts = parse_ffid(entry.ffid)
    img_path = resolve_source_path(
        source_dir,
        entry.source_image,
        ffid=entry.ffid,
        site=parts.site,
        original_file=entry.ff_original_file,
        is_heightmap=False,
    )
    if img_path is None:
        if entry.optional:
            report.inbox_skipped.append(f"{entry.ffid} (optional source absent)")
            return
        raise FileNotFoundError(
            f"fixture {entry.ffid!r}: could not locate inbox source image {entry.source_image!r} in {source_dir}"
        )

    img_name = entry.inbox_image_name or img_path.name
    inbox_img_key = f"{inbox_prefix}{img_name}"
    done_img_key = f"{done_prefix}{img_name}"

    if bucket.exists(inbox_img_key) or bucket.exists(done_img_key):
        report.inbox_skipped.append(inbox_img_key)
    else:
        res = bucket.put_immutable_file(inbox_img_key, img_path)
        if res.outcome is PutOutcome.WRITTEN:
            report.s3_objects_written += 1
        report.inbox_uploaded.append(inbox_img_key)

    if entry.source_heightmap is not None:
        hm_path = resolve_source_path(
            source_dir,
            entry.source_heightmap,
            ffid=entry.ffid,
            site=parts.site,
            is_heightmap=True,
        )
        if hm_path is not None:
            hm_name = entry.inbox_heightmap_name or hm_path.name
            inbox_hm_key = f"{inbox_prefix}{hm_name}"
            done_hm_key = f"{done_prefix}{hm_name}"
            if bucket.exists(inbox_hm_key) or bucket.exists(done_hm_key):
                report.inbox_skipped.append(inbox_hm_key)
            else:
                res = bucket.put_immutable_file(inbox_hm_key, hm_path)
                if res.outcome is PutOutcome.WRITTEN:
                    report.s3_objects_written += 1
                report.inbox_uploaded.append(inbox_hm_key)


def _seed_ingest_entry(
    entry: FixtureEntry,
    *,
    source_dir: Path,
    rois_csv: Path | None,
    imagery: ObjectStore,
    client: Any,
    report: SeedReport,
) -> None:
    parts = parse_ffid(entry.ffid)
    img_path = resolve_source_path(
        source_dir,
        entry.source_image,
        ffid=entry.ffid,
        site=parts.site,
        original_file=entry.ff_original_file,
        is_heightmap=False,
    )
    if img_path is None:
        if entry.optional:
            report.fullframes_skipped.append(f"{entry.ffid} (optional source absent)")
            return
        raise FileNotFoundError(
            f"fixture {entry.ffid!r}: could not locate source image {entry.source_image!r} in {source_dir}"
        )

    hm_path: Path | None = None
    if entry.source_heightmap is not None:
        hm_path = resolve_source_path(
            source_dir,
            entry.source_heightmap,
            ffid=entry.ffid,
            site=parts.site,
            is_heightmap=True,
        )

    fullres_key = keys.fullframe_fullres(parts.site, entry.ffid)
    ls_key = keys.fullframe_labelstudio(parts.site, entry.ffid)
    hm_key = keys.fullframe_heightmap(parts.site, entry.ffid) if hm_path is not None else None

    width, height = image_size(img_path)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        if imagery.head_sha256(fullres_key) is None:
            png_path = write_fullres_png(img_path, tmp_dir / "fullres.png")
            res = imagery.put_immutable_file(fullres_key, png_path, content_type="image/png")
            if res.outcome is PutOutcome.WRITTEN:
                report.s3_objects_written += 1

        if imagery.head_sha256(ls_key) is None:
            webp_path = tmp_dir / "labelstudio.webp"
            write_labelstudio_webp(img_path, webp_path)
            res = imagery.put_immutable_file(ls_key, webp_path, content_type="image/webp")
            if res.outcome is PutOutcome.WRITTEN:
                report.s3_objects_written += 1

        if hm_path is not None and hm_key is not None and imagery.head_sha256(hm_key) is None:
            npz_path = tmp_dir / "heightmap.npz"
            write_heightmap_npz(hm_path, npz_path)
            res = imagery.put_immutable_file(hm_key, npz_path, content_type="application/x-npz")
            if res.outcome is PutOutcome.WRITTEN:
                report.s3_objects_written += 1

    existing_ff = client.get_fullframe(entry.ffid)
    if existing_ff is None or (hm_key is not None and existing_ff.heightmap_key is None):
        client.register_fullframe(
            FullframeRegistration(
                site=parts.site,
                sample=parts.sample,
                nof=parts.nof,
                internal_id=parts.internal_id,
                ffid=entry.ffid,
                zoom=parts.zoom,
                focus_area=parts.focus_area,
                instrument_id=entry.instrument_id,
                acquired_at=entry.acquired_at,
                width=width,
                height=height,
                ff_key=fullres_key,
                heightmap_key=hm_key,
                pixel_size_um=entry.pixel_size_um,
                pixel_size_y_um=entry.pixel_size_y_um,
                slide_id=entry.slide_id,
                ff_original_file=entry.ff_original_file or img_path.name,
                site_parts=parts.site_parts,
                sample_parts=parts.sample_parts,
            )
        )
        report.fullframes_registered.append(entry.ffid)
    else:
        report.fullframes_skipped.append(entry.ffid)

    # Seed ROI states (idempotent via fixed deterministic revision_ids).
    roi_specs: list[InlineRoiSpec] = list(entry.inline_rois)
    if not roi_specs and entry.import_rois and rois_csv is not None and rois_csv.is_file():
        roi_specs = _read_rois_for_ffid(rois_csv, entry.ffid)

    records_to_write: list[RoiStateRecord] = []
    for spec in roi_specs:
        num = roi_number(spec.roiid)
        rev_id = f"seed-{entry.ffid}-roi{num:05d}"
        records_to_write.append(
            RoiStateRecord(
                identity=CatalogueIdentity(
                    site=parts.site,
                    ssid=parts.ssid,
                    ffid=entry.ffid,
                    roiid=spec.roiid,
                    objid=spec.objid,
                ),
                action=CatalogueAction.CREATED,
                roi_class=spec.roi_class,
                bbox=spec.bbox,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN,
                    producer_id=SEED_PRODUCER_ID,
                    revision_id=rev_id,
                    recorded_at=entry.acquired_at,
                ),
            )
        )

    if entry.token_roi_number is not None:
        created_tok, deleted_tok = build_token_roi_records(
            site=parts.site,
            ssid=parts.ssid,
            ffid=entry.ffid,
            number=entry.token_roi_number,
            revision_prefix=f"seed-{entry.ffid}",
            producer_id=SEED_PRODUCER_ID,
            recorded_at=entry.acquired_at,
        )
        records_to_write.extend([created_tok, deleted_tok])

    if records_to_write:
        existing_revs = {
            row.revision_id for row in client.index_rows(RecordType.ROI_STATE, ffid=entry.ffid)
        }
        missing = [
            rec for rec in records_to_write if rec.provenance.revision_id not in existing_revs
        ]
        if missing:
            client.write_roi_states(missing)
            report.roi_states_written += len(missing)


def _seed_model_entry(
    entry: ModelFixtureEntry,
    *,
    source_dir: Path,
    bucket: ObjectStore,
    models_prefix: str,
    client: Any,
    report: SeedReport,
) -> None:
    model_path = source_dir / entry.source_path
    if not model_path.is_file():
        if entry.optional:
            report.models_skipped.append(f"{entry.name} (optional source absent)")
            return
        raise FileNotFoundError(
            f"model fixture {entry.name!r}: could not locate {entry.source_path!r} in {source_dir}"
        )

    s3_key = f"{models_prefix}{entry.name}"
    digest = sha256_file(model_path)
    res = bucket.put_immutable_file(s3_key, model_path, content_type="application/octet-stream")
    if res.outcome is PutOutcome.WRITTEN:
        report.s3_objects_written += 1

    if client.get_model(digest) is None:
        client.register_model(
            ModelRegistration(
                name=entry.name,
                sha256=digest,
                size_bytes=model_path.stat().st_size,
                s3_key=s3_key,
                task=entry.task,
                framework=entry.framework,
                notes=entry.notes,
            )
        )
        report.models_registered.append(f"{entry.name} ({digest[:12]})")
    else:
        report.models_skipped.append(f"{entry.name} ({digest[:12]})")


def seed_dev(
    manifest: FixtureManifest,
    *,
    source_dir: Path,
    rois_csv: Path | None = None,
    settings: Settings | None = None,
    ensure_bucket: bool = True,
) -> SeedReport:
    """Seed a development stack idempotently from ``manifest`` and ``source_dir``."""
    cfg = Settings.from_env() if settings is None else settings
    bucket = cfg.bucket_store()
    imagery = cfg.store()
    if ensure_bucket:
        _ensure_bucket(bucket)

    report = SeedReport()
    with cfg.catalogue_client() as client:
        for model_entry in manifest.models:
            _seed_model_entry(
                model_entry,
                source_dir=source_dir,
                bucket=bucket,
                models_prefix=cfg.s3_models_prefix,
                client=client,
                report=report,
            )
        for entry in manifest.fixtures:
            if entry.delivery is FixtureDelivery.INBOX:
                _seed_inbox_entry(
                    entry,
                    source_dir=source_dir,
                    bucket=bucket,
                    inbox_prefix=cfg.s3_inbox_prefix,
                    done_prefix=cfg.s3_inbox_done_prefix,
                    report=report,
                )
            else:
                _seed_ingest_entry(
                    entry,
                    source_dir=source_dir,
                    rois_csv=rois_csv,
                    imagery=imagery,
                    client=client,
                    report=report,
                )
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently seed a development ichthyoflow stack from a fixture manifest."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        required=True,
        help="Directory holding raw fixture imagery and optional heightmaps/rois.csv.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Path to fixture manifest YAML (default: bundled dev_fixtures.yaml).",
    )
    parser.add_argument(
        "--rois-csv",
        type=Path,
        default=None,
        help="Optional rois.csv path (default: <source-dir>/rois.csv if present).",
    )
    args = parser.parse_args(argv)

    source_dir = args.source_dir.resolve()
    if not source_dir.is_dir():
        sys.exit(f"ichthyoflow.seed: source directory does not exist: {source_dir}")

    rois_csv = args.rois_csv.resolve() if args.rois_csv else (source_dir / "rois.csv")
    if not rois_csv.is_file():
        rois_csv = None

    manifest = load_manifest(args.manifest)
    report = seed_dev(manifest, source_dir=source_dir, rois_csv=rois_csv)
    print(yaml.safe_dump(report.as_dict(), sort_keys=False))


if __name__ == "__main__":
    main()
