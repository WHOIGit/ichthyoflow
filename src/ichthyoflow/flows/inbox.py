"""Ingest raw inbox files using the metadata submitted by the adoption form."""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from prefect import flow, get_run_logger, task
from prefect.runtime import flow_run, task_run

from ichthyoflow.core import keys
from ichthyoflow.core.fullframe import (
    image_size,
    write_fullres_png,
    write_heightmap_npz,
    write_labelstudio_webp,
)
from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.schemas.catalogue import (
    FullframeRegistration,
    ProcessingProvenance,
    ProducerKind,
    S3ObjectRef,
)
from ichthyoflow.schemas.ingestion import FullframeProducts, InboxIngestRequest
from ichthyoflow.settings import Settings
from ichthyoflow.stores.registry import OperationStatus
from ichthyoflow.stores.s3 import ObjectStore

OP_KIND = "ingest_inbox"


def _done_key(inbox_key: str, inbox_prefix: str, done_prefix: str) -> str:
    if not inbox_key.startswith(inbox_prefix):
        raise ValueError(f"inbox key {inbox_key!r} does not start with {inbox_prefix!r}")
    return done_prefix + inbox_key[len(inbox_prefix) :]


def _s3_last_modified(bucket: ObjectStore, key: str) -> datetime:
    resp = bucket.client.head_object(Bucket=bucket.bucket, Key=bucket.full_key(key))
    ts = resp["LastModified"]
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


@task
def execute_inbox_ingest(request: InboxIngestRequest) -> FullframeProducts:
    """Validate one inbox submission, produce canonical products, register, and move raw files to done."""
    logger = get_run_logger()
    settings = Settings.from_env()
    bucket = settings.bucket_store()
    imagery = settings.store()
    inbox_prefix = settings.s3_inbox_prefix
    done_prefix = settings.s3_inbox_done_prefix

    ledger = settings.ops_ledger()
    parts = parse_ffid(request.ffid)
    if request.site is not None and request.site != parts.site:
        raise ValueError(f"{request.raw_image_key!r}: site {request.site!r} disagrees with ffid site {parts.site!r}")
    if request.ssid is not None and request.ssid != parts.ssid:
        raise ValueError(f"{request.raw_image_key!r}: ssid {request.ssid!r} disagrees with ffid ssid {parts.ssid!r}")
    if request.zoom is not None and request.zoom != parts.zoom:
        raise ValueError(f"{request.raw_image_key!r}: zoom {request.zoom!r} disagrees with ffid zoom {parts.zoom!r}")
    if request.focus_area is not None and request.focus_area != parts.focus_area:
        raise ValueError(
            f"{request.raw_image_key!r}: focus_area {request.focus_area!r} disagrees with ffid focus_area {parts.focus_area!r}"
        )

    existing_op = ledger.get_operation(f"{OP_KIND}:{request.ffid}")
    submission = request.model_dump(mode="json")
    resuming_incomplete = existing_op is not None and existing_op.status != OperationStatus.COMPLETE
    if resuming_incomplete and existing_op.detail.get("request") != submission:
        raise ValueError(f"An unfinished ingest for {request.ffid} has different submitted metadata.")

    if not request.raw_image_key.startswith(inbox_prefix):
        raise FileNotFoundError(f"raw image {request.raw_image_key!r} not found in inbox")
    raw_done_key = _done_key(request.raw_image_key, inbox_prefix, done_prefix)
    raw_in_inbox = bucket.exists(request.raw_image_key)
    if not raw_in_inbox and not (resuming_incomplete and bucket.exists(raw_done_key)):
        raise FileNotFoundError(f"raw image {request.raw_image_key!r} not found in inbox")

    hm_done_key: str | None = None
    hm_in_inbox = False
    if request.raw_heightmap_key is not None:
        if not request.raw_heightmap_key.startswith(inbox_prefix):
            raise FileNotFoundError(f"raw heightmap {request.raw_heightmap_key!r} not found in inbox")
        hm_done_key = _done_key(request.raw_heightmap_key, inbox_prefix, done_prefix)
        hm_in_inbox = bucket.exists(request.raw_heightmap_key)
        if not hm_in_inbox and not (resuming_incomplete and bucket.exists(hm_done_key)):
            raise FileNotFoundError(f"raw heightmap {request.raw_heightmap_key!r} not found in inbox")

    initial_acquired_at = request.acquired_at or _s3_last_modified(
        bucket, request.raw_image_key if raw_in_inbox else raw_done_key
    )
    if initial_acquired_at.tzinfo is None:
        initial_acquired_at = initial_acquired_at.replace(tzinfo=timezone.utc)

    op = ledger.begin_operation(
        f"{OP_KIND}:{request.ffid}",
        kind=OP_KIND,
        target=request.ffid,
        detail={
            "revision_id": f"inbox-{uuid.uuid4().hex[:12]}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "acquired_at": initial_acquired_at.isoformat(),
            "request": submission,
        },
    )
    if op.status == OperationStatus.COMPLETE:
        raise FileNotFoundError(f"{request.ffid} has already been ingested")
    if op.detail.get("request") != submission:
        raise ValueError(f"Conflicting ingest submission for {request.ffid}")
    acquired_at_raw = op.detail.get("acquired_at")
    acquired_at = (
        datetime.fromisoformat(acquired_at_raw) if acquired_at_raw else initial_acquired_at
    )
    if acquired_at.tzinfo is None:
        acquired_at = acquired_at.replace(tzinfo=timezone.utc)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            if raw_in_inbox:
                raw_img_local = bucket.get_file(
                    request.raw_image_key,
                    tmp_dir / PurePosixPath(request.raw_image_key).name,
                    verify=False,
                )
            else:
                raw_img_local = bucket.get_file(
                    raw_done_key,
                    tmp_dir / PurePosixPath(request.raw_image_key).name,
                    verify=True,
                )

            raw_hm_local: Path | None = None
            if request.raw_heightmap_key is not None:
                if hm_in_inbox:
                    raw_hm_local = bucket.get_file(
                        request.raw_heightmap_key,
                        tmp_dir / PurePosixPath(request.raw_heightmap_key).name,
                        verify=False,
                    )
                else:
                    assert hm_done_key is not None
                    raw_hm_local = bucket.get_file(
                        hm_done_key,
                        tmp_dir / PurePosixPath(request.raw_heightmap_key).name,
                        verify=True,
                    )

            width, height = image_size(raw_img_local)

            # Copy raw files to done prefix via immutable check BEFORE deleting anything
            # from inbox and BEFORE registering: any conflict aborts cleanly with inbox intact.
            raw_done_res = bucket.put_immutable_file(raw_done_key, raw_img_local)
            hm_done_res = (
                bucket.put_immutable_file(hm_done_key, raw_hm_local)
                if hm_done_key is not None and raw_hm_local is not None
                else None
            )

            # Convert & write canonical fullframe products (immutable, never overwrite different content).
            fullres_key = keys.fullframe_fullres(parts.site, parts.ffid)
            png_path = write_fullres_png(raw_img_local, tmp_dir / "fullres.png")
            fullres_res = imagery.put_immutable_file(fullres_key, png_path, content_type="image/png")

            ls_key = keys.fullframe_labelstudio(parts.site, parts.ffid)
            if (existing_ls := imagery.head_sha256(ls_key)) is not None:
                ls_sha = existing_ls
            else:
                webp_path = tmp_dir / "labelstudio.webp"
                write_labelstudio_webp(raw_img_local, webp_path)
                ls_sha = imagery.put_immutable_file(
                    ls_key, webp_path, content_type="image/webp"
                ).sha256

            hm_ref: S3ObjectRef | None = None
            hm_key: str | None = None
            if raw_hm_local is not None:
                hm_key = keys.fullframe_heightmap(parts.site, parts.ffid)
                if (existing_hm := imagery.head_sha256(hm_key)) is not None:
                    hm_sha = existing_hm
                else:
                    npz_path = tmp_dir / "heightmap.npz"
                    hm_w, hm_h = write_heightmap_npz(raw_hm_local, npz_path)
                    hm_sha = imagery.put_immutable_file(
                        hm_key, npz_path, content_type="application/x-npz"
                    ).sha256
                    if (hm_w, hm_h) != (width, height):
                        logger.error(
                            "%s: heightmap %dx%d differs from fullframe %dx%d",
                            parts.ffid,
                            hm_w,
                            hm_h,
                            width,
                            height,
                        )
                hm_ref = S3ObjectRef(
                    bucket=imagery.bucket,
                    key=hm_key,
                    checksum_sha256=hm_sha,
                    media_type="application/x-npz",
                )

        # Register in ichthyolith-db with done keys and SHA-256s.
        registration = FullframeRegistration(
            site=parts.site,
            sample=parts.sample,
            nof=parts.nof,
            internal_id=parts.internal_id,
            ffid=parts.ffid,
            zoom=parts.zoom,
            focus_area=parts.focus_area,
            instrument_id=request.instrument_id,
            acquired_at=acquired_at,
            width=width,
            height=height,
            ff_key=fullres_key,
            heightmap_key=hm_key,
            pixel_size_um=request.pixel_size_um,
            pixel_size_y_um=request.pixel_size_y_um,
            slide_id=request.slide_id,
            ff_original_file=request.ff_original_file or PurePosixPath(request.raw_image_key).name,
            raw_done_key=raw_done_key,
            raw_done_sha256=raw_done_res.sha256,
            heightmap_done_key=hm_done_key,
            heightmap_done_sha256=hm_done_res.sha256 if hm_done_res else None,
            site_parts=parts.site_parts,
            sample_parts=parts.sample_parts,
        )
        with settings.catalogue_client() as client:
            client.register_fullframe(registration)

        # Verify done objects match their SHA-256s before deleting inbox copies.
        if bucket.head_sha256(raw_done_key) != raw_done_res.sha256:
            raise RuntimeError(f"done object SHA-256 mismatch for {raw_done_key!r}")
        if hm_done_key is not None and hm_done_res is not None:
            if bucket.head_sha256(hm_done_key) != hm_done_res.sha256:
                raise RuntimeError(f"done object SHA-256 mismatch for {hm_done_key!r}")

        if bucket.exists(request.raw_image_key):
            bucket.delete(request.raw_image_key)
        if request.raw_heightmap_key is not None and bucket.exists(request.raw_heightmap_key):
            bucket.delete(request.raw_heightmap_key)

        ledger.complete_operation(op.op_id)
    except BaseException as error:
        ledger.fail_operation(op.op_id, repr(error)[:500])
        raise

    logger.info(
        "ingested %s from %s; moved raw files to %s",
        parts.ffid,
        request.raw_image_key,
        done_prefix,
    )
    return FullframeProducts(
        ffid=parts.ffid,
        fullres_png=S3ObjectRef(
            bucket=imagery.bucket,
            key=fullres_key,
            checksum_sha256=fullres_res.sha256,
            media_type="image/png",
        ),
        labelstudio_webp=S3ObjectRef(
            bucket=imagery.bucket,
            key=ls_key,
            checksum_sha256=ls_sha,
            media_type="image/webp",
        ),
        heightmap_npz=hm_ref,
        provenance=ProcessingProvenance(
            producer_kind=ProducerKind.SYSTEM,
            producer_id="ichthyoflow-inbox",
            revision_id=op.detail["revision_id"],
            recorded_at=datetime.fromisoformat(op.detail["recorded_at"]),
            prefect_flow_run_id=flow_run.id,
            prefect_task_run_id=task_run.id,
        ),
    )


@flow(name="ingest-inbox")
def ingest_inbox(request: InboxIngestRequest) -> FullframeProducts:
    """Register one reviewed inbox image and archive its raw source files."""
    return execute_inbox_ingest(request)
