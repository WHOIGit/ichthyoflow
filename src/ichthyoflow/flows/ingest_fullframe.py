"""Process A, step 1: ingest one fullframe and create its fullframe products.

    begin operation (ops SQL) -> register fullframe (ichthyolith-db)
    -> fullres PNG + Label Studio WebP + heightmap NPZ (S3, in parallel)
    -> complete operation (ops SQL)

Detection (sati) is a later step and not part of this flow.
Re-running is safe: registration is idempotent, products already in S3 are
reused, and the operation keeps the durable revision id it was first given.
"""

from __future__ import annotations

import argparse
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.runtime import flow_run, task_run
from pydantic import BaseModel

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
from ichthyoflow.schemas.ingestion import (
    FullframeIngestRequest,
    FullframeProducts,
    LocalFileRef,
    SourceRef,
)
from ichthyoflow.settings import Settings
from ichthyoflow.stores.s3 import ImmutableKeyConflict, ObjectStore

OP_KIND = "ingest_fullframe"


class IngestTicket(BaseModel):
    """What later tasks need from registration. Small and serializable, like every task result."""

    op_id: str
    revision_id: str
    recorded_at: datetime
    site: str
    ffid: str
    width: int
    height: int


def retry_unless_conflict(task, task_run, state) -> bool:
    """Retry transient failures, not ImmutableKeyConflict (different content already stored)."""
    return not isinstance(state.result(raise_on_failure=False), ImmutableKeyConflict)


def _local_source(ref: SourceRef, settings: Settings, workdir: Path) -> Path:
    """A local path for a source: the file itself, or a download from S3."""
    if isinstance(ref, LocalFileRef):
        return Path(ref.path)
    if ref.bucket != settings.s3_bucket:
        raise ValueError(
            f"source bucket {ref.bucket!r} is not the configured bucket {settings.s3_bucket!r}"
        )
    store = settings.store()
    if store.exists(ref.key):
        return store.get_file(ref.key, workdir / Path(ref.key).name, verify=False)
    bucket_store = settings.bucket_store()
    if bucket_store.exists(ref.key):
        return bucket_store.get_file(ref.key, workdir / Path(ref.key).name, verify=False)
    raise FileNotFoundError(f"S3 source key {ref.key!r} not found in bucket {ref.bucket!r}")


def _ref(store: ObjectStore, key: str, sha256: str, media_type: str) -> S3ObjectRef:
    return S3ObjectRef(bucket=store.bucket, key=key, checksum_sha256=sha256, media_type=media_type)


@task
def begin_ingest(request: FullframeIngestRequest) -> IngestTicket:
    """Open the operational record and register the fullframe in ``ichthyolith-db``.

    The operation's ``revision_id`` and ``recorded_at`` are minted on the first attempt
    and stored in the operational ledger; retries and re-runs get the same values back.
    """
    settings = Settings.from_env()
    parts = parse_ffid(request.ffid)
    if (parts.ssid, parts.site) != (request.ssid, request.site):
        raise ValueError(
            f"{request.ffid}: parsed ssid/site {parts.ssid}/{parts.site} disagree with the request"
        )
    ledger = settings.ops_ledger()
    op = ledger.begin_operation(
        f"{OP_KIND}:{request.ffid}",
        kind=OP_KIND,
        target=request.ffid,
        detail={
            "revision_id": f"ingest-{uuid.uuid4().hex[:12]}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    try:
        with tempfile.TemporaryDirectory() as tmp:
            width, height = image_size(_local_source(request.source_image, settings, Path(tmp)))
        registration = FullframeRegistration(
            site=parts.site,
            sample=parts.sample,
            nof=parts.nof,
            internal_id=parts.internal_id,
            ffid=request.ffid,
            zoom=parts.zoom,
            focus_area=parts.focus_area,
            instrument_id=request.instrument,
            imaging_configuration_id=request.imaging_configuration_id,
            acquired_at=request.acquired_at,
            width=width,
            height=height,
            ff_key=keys.fullframe_fullres(parts.site, request.ffid),
            heightmap_key=(
                keys.fullframe_heightmap(parts.site, request.ffid)
                if request.source_heightmap
                else None
            ),
            pixel_size_um=request.pixel_size_um,
            pixel_size_y_um=request.pixel_size_y_um,
            slide_id=request.slide_id,
            ff_original_file=request.ff_original_file,
            raw_done_key=request.raw_done_key,
            raw_done_sha256=request.raw_done_sha256,
            heightmap_done_key=request.heightmap_done_key,
            heightmap_done_sha256=request.heightmap_done_sha256,
            config_done_key=request.config_done_key,
            config_done_sha256=request.config_done_sha256,
            site_parts=parts.site_parts,
            sample_parts=parts.sample_parts,
        )
        with settings.catalogue_client() as client:
            client.register_fullframe(registration)
    except BaseException as error:
        ledger.fail_operation(op.op_id, repr(error)[:500])
        raise

    get_run_logger().info(
        "registered %s (%dx%d), operation %s: %s, attempt %d",
        request.ffid,
        width,
        height,
        op.op_id,
        op.status,
        op.attempts,
    )
    return IngestTicket(
        op_id=op.op_id,
        revision_id=op.detail["revision_id"],
        recorded_at=datetime.fromisoformat(op.detail["recorded_at"]),
        site=parts.site,
        ffid=request.ffid,
        width=width,
        height=height,
    )


@task(retries=2, retry_delay_seconds=5, retry_condition_fn=retry_unless_conflict)
def store_fullres(request: FullframeIngestRequest, ticket: IngestTicket) -> S3ObjectRef:
    settings = Settings.from_env()
    store = settings.store()
    key = keys.fullframe_fullres(ticket.site, ticket.ffid)
    with tempfile.TemporaryDirectory() as tmp:
        src = _local_source(request.source_image, settings, Path(tmp))
        png = write_fullres_png(src, Path(tmp) / "fullres.png")
        result = store.put_immutable_file(key, png, content_type="image/png")
    get_run_logger().info("%s: %s", key, result.outcome.value)
    return _ref(store, key, result.sha256, "image/png")


@task(retries=2, retry_delay_seconds=5, retry_condition_fn=retry_unless_conflict)
def store_labelstudio(request: FullframeIngestRequest, ticket: IngestTicket) -> S3ObjectRef:
    """Render the WebP only if absent: a re-render under another Pillow could differ by a byte."""
    settings = Settings.from_env()
    store = settings.store()
    key = keys.fullframe_labelstudio(ticket.site, ticket.ffid)
    if (existing := store.head_sha256(key)) is not None:
        get_run_logger().info("%s: already present, not re-rendered", key)
        return _ref(store, key, existing, "image/webp")
    with tempfile.TemporaryDirectory() as tmp:
        src = _local_source(request.source_image, settings, Path(tmp))
        webp = Path(tmp) / "labelstudio.webp"
        size = write_labelstudio_webp(src, webp)
        result = store.put_immutable_file(key, webp, content_type="image/webp")
    get_run_logger().info("%s: %s (%dx%d)", key, result.outcome.value, *size)
    return _ref(store, key, result.sha256, "image/webp")


@task(retries=2, retry_delay_seconds=5, retry_condition_fn=retry_unless_conflict)
def store_heightmap(request: FullframeIngestRequest, ticket: IngestTicket) -> S3ObjectRef | None:
    logger = get_run_logger()
    if request.source_heightmap is None:
        logger.info("%s: no height export; no heightmap key (spec)", ticket.ffid)
        return None
    settings = Settings.from_env()
    store = settings.store()
    key = keys.fullframe_heightmap(ticket.site, ticket.ffid)
    if (existing := store.head_sha256(key)) is not None:
        logger.info("%s: already present", key)
        return _ref(store, key, existing, "application/x-npz")
    with tempfile.TemporaryDirectory() as tmp:
        src = _local_source(request.source_heightmap, settings, Path(tmp))
        npz = Path(tmp) / "heightmap.npz"
        width, height = write_heightmap_npz(src, npz)
        result = store.put_immutable_file(key, npz, content_type="application/x-npz")
    if (width, height) != (ticket.width, ticket.height):
        # stored unchanged per spec; ROI heightmap products will be skipped for this ffid
        logger.error(
            "%s: heightmap %dx%d differs from fullframe %dx%d",
            ticket.ffid,
            width,
            height,
            ticket.width,
            ticket.height,
        )
    logger.info("%s: %s", key, result.outcome.value)
    return _ref(store, key, result.sha256, "application/x-npz")


@task
def finish_ingest(
    ticket: IngestTicket,
    fullres: S3ObjectRef,
    labelstudio: S3ObjectRef,
    heightmap: S3ObjectRef | None,
) -> FullframeProducts:
    settings = Settings.from_env()
    settings.ops_ledger().complete_operation(ticket.op_id)
    return FullframeProducts(
        ffid=ticket.ffid,
        fullres_png=fullres,
        labelstudio_webp=labelstudio,
        heightmap_npz=heightmap,
        provenance=ProcessingProvenance(
            producer_kind=ProducerKind.SYSTEM,
            producer_id="ichthyoflow",
            revision_id=ticket.revision_id,
            recorded_at=ticket.recorded_at,
            prefect_flow_run_id=flow_run.id,
            prefect_task_run_id=task_run.id,
        ),
    )


@flow(name="ingest-fullframe")
def ingest_fullframe(request: FullframeIngestRequest) -> FullframeProducts:
    ticket = begin_ingest(request)
    try:
        # the three products are independent: run them concurrently
        fullres = store_fullres.submit(request, ticket)
        labelstudio = store_labelstudio.submit(request, ticket)
        heightmap = store_heightmap.submit(request, ticket)
        return finish_ingest(ticket, fullres.result(), labelstudio.result(), heightmap.result())
    except BaseException as error:
        # leave the operation on the reconciliation worklist with its reason
        Settings.from_env().ops_ledger().fail_operation(ticket.op_id, repr(error)[:500])
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest one fullframe into S3 + ichthyolith-db.")
    parser.add_argument("ffid")
    parser.add_argument("--image", required=True, type=Path, help="source image (PNG stored as is; else converted)")
    parser.add_argument("--heightmap", type=Path, help="height export: .csv, .npy, or .npz (2-D float32); stored as .npz")
    parser.add_argument("--instrument", default="whoi_keyence")
    parser.add_argument(
        "--acquired-at",
        type=datetime.fromisoformat,
        help="acquisition time (ISO 8601); default: the image file's modification time",
    )
    parser.add_argument("--pixel-size-um", type=float)
    parser.add_argument("--pixel-size-y-um", type=float, help="pixel height, only for non-square pixels")
    parser.add_argument("--slide-id")
    args = parser.parse_args()

    parts = parse_ffid(args.ffid)
    image = args.image.resolve()
    acquired = args.acquired_at or datetime.fromtimestamp(image.stat().st_mtime, tz=timezone.utc)
    if args.acquired_at is None:
        print(f"note: no --acquired-at; using the image's mtime {acquired.isoformat()}")
    if acquired.tzinfo is None:
        acquired = acquired.replace(tzinfo=timezone.utc)
    request = FullframeIngestRequest(
        site=parts.site,
        ssid=parts.ssid,
        ffid=args.ffid,
        source_image=LocalFileRef(path=str(image)),
        source_heightmap=LocalFileRef(path=str(args.heightmap.resolve())) if args.heightmap else None,
        acquired_at=acquired,
        instrument=args.instrument,
        pixel_size_um=args.pixel_size_um,
        pixel_size_y_um=args.pixel_size_y_um,
        slide_id=args.slide_id,
        ff_original_file=image.name,
    )
    products = ingest_fullframe(request)
    print(products.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
