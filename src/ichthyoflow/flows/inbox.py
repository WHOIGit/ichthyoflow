"""Inbox pre-ingest and ingest flows (tasks 5.1a and 5.1b).

- ``prepare_inbox_ingest``: scans ``ichthyoflow_inbox/`` (ignoring ``.yaml``/``.yml``),
  pairs each ``.tif``/``.tiff``/``.png`` with its optional height export
  (``.csv``/``.npy``/``.npz``) by stem, parses names into proposed ``ffid``s and
  registration facts where possible, and writes one ``{stem}.ingest-config.yaml``
  per fullframe for human review. Never registers or ingests anything.
- ``ingest_inbox``: reads one per-fullframe config key, validates it before writing
  (honouring ``skip``), converts the raw image to lossless PNG in ``fullframe_fullres/``
  and optional heightmap to float32 NPZ in ``fullframe_heightmaps/``, registers the
  ``ffid`` and metadata (including done keys and SHA-256s) in ``ichthyolith-db``,
  and moves raw files and config to ``ichthyoflow_inbox_done/`` (copy, verify SHA-256,
  then delete; never overwrite).
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import yaml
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
from ichthyoflow.schemas.ingestion import FullframeProducts, InboxIngestConfig
from ichthyoflow.settings import Settings
from ichthyoflow.stores.registry import OperationStatus
from ichthyoflow.stores.s3 import ObjectStore

IMAGE_SUFFIXES = frozenset({".tif", ".tiff", ".png"})
HEIGHTMAP_SUFFIXES = frozenset({".csv", ".npy", ".npz"})
CONFIG_SUFFIXES = frozenset({".yaml", ".yml"})
CONFIG_FILENAME_SUFFIX = ".ingest-config.yaml"
OP_KIND = "ingest_inbox"


def _relative_stem(key: str, prefix: str) -> str:
    rel = key[len(prefix) :] if key.startswith(prefix) else key
    p = PurePosixPath(rel)
    parent = "" if str(p.parent) == "." else f"{p.parent}/"
    return f"{parent}{p.stem}"


def _done_key(inbox_key: str, inbox_prefix: str, done_prefix: str) -> str:
    if not inbox_key.startswith(inbox_prefix):
        raise ValueError(f"inbox key {inbox_key!r} does not start with {inbox_prefix!r}")
    return done_prefix + inbox_key[len(inbox_prefix) :]


def _build_proposed_config(
    *,
    raw_image_key: str,
    raw_heightmap_key: str | None,
    default_instrument_id: str | None = None,
) -> InboxIngestConfig:
    filename = PurePosixPath(raw_image_key).name
    stem = PurePosixPath(raw_image_key).stem
    try:
        parts = parse_ffid(stem)
    except ValueError:
        return InboxIngestConfig(
            skip=False,
            raw_image_key=raw_image_key,
            raw_heightmap_key=raw_heightmap_key,
            ffid=None,
            site=None,
            ssid=None,
            zoom=None,
            focus_area=None,
            instrument_id=default_instrument_id,
            ff_original_file=filename,
            notes=f"filename {filename!r} could not be parsed as an ffid; fill ffid and instrument_id before ingest",
        )

    note = (
        None
        if default_instrument_id
        else "fill instrument_id (e.g. whoi_keyence) before running ingest_inbox"
    )
    return InboxIngestConfig(
        skip=False,
        raw_image_key=raw_image_key,
        raw_heightmap_key=raw_heightmap_key,
        ffid=parts.ffid,
        site=parts.site,
        ssid=parts.ssid,
        zoom=parts.zoom,
        focus_area=parts.focus_area,
        instrument_id=default_instrument_id,
        ff_original_file=filename,
        notes=note,
    )


def _dump_config_yaml(cfg: InboxIngestConfig) -> bytes:
    data = cfg.model_dump(mode="json")
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode("utf-8")


@task
def propose_inbox_configs(
    inbox_prefix: str | None = None,
    default_instrument_id: str | None = None,
) -> list[str]:
    """List the inbox, pair images with heightmaps by stem, and write per-fullframe YAML configs."""
    logger = get_run_logger()
    settings = Settings.from_env()
    bucket = settings.bucket_store()
    prefix = inbox_prefix if inbox_prefix is not None else settings.s3_inbox_prefix
    if prefix and not prefix.endswith("/"):
        prefix = f"{prefix}/"

    all_keys = bucket.list_keys(prefix)
    images_by_stem: dict[str, str] = {}
    heightmaps_by_stem: dict[str, str] = {}

    for key in all_keys:
        if key.endswith("/"):
            continue
        suffix = PurePosixPath(key).suffix.lower()
        if suffix in CONFIG_SUFFIXES:
            continue
        rel_stem = _relative_stem(key, prefix)
        if suffix in IMAGE_SUFFIXES:
            images_by_stem[rel_stem] = key
        elif suffix in HEIGHTMAP_SUFFIXES:
            heightmaps_by_stem[rel_stem] = key

    written_configs: list[str] = []
    for rel_stem, image_key in sorted(images_by_stem.items()):
        config_key = f"{prefix}{rel_stem}{CONFIG_FILENAME_SUFFIX}"
        if bucket.exists(config_key):
            logger.info("%s: config already exists, leaving untouched", config_key)
            written_configs.append(config_key)
            continue
        cfg = _build_proposed_config(
            raw_image_key=image_key,
            raw_heightmap_key=heightmaps_by_stem.get(rel_stem),
            default_instrument_id=default_instrument_id,
        )
        bucket.put_replaceable(
            config_key, _dump_config_yaml(cfg), content_type="application/yaml"
        )
        logger.info(
            "%s: proposed config for %s (ffid=%s, heightmap=%s)",
            config_key,
            image_key,
            cfg.ffid or "<empty>",
            cfg.raw_heightmap_key or "<none>",
        )
        written_configs.append(config_key)

    return written_configs


@flow(name="prepare-inbox-ingest")
def prepare_inbox_ingest(
    inbox_prefix: str | None = None,
    default_instrument_id: str | None = None,
) -> list[str]:
    """Propose one ``.ingest-config.yaml`` per fullframe in the inbox without ingesting anything."""
    return propose_inbox_configs(
        inbox_prefix=inbox_prefix,
        default_instrument_id=default_instrument_id,
    )


def _s3_last_modified(bucket: ObjectStore, key: str) -> datetime:
    resp = bucket.client.head_object(Bucket=bucket.bucket, Key=bucket.full_key(key))
    ts = resp["LastModified"]
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


@task
def execute_inbox_ingest(config_key: str) -> FullframeProducts | None:
    """Validate one inbox config, produce canonical products, register, and move raw files to done."""
    logger = get_run_logger()
    settings = Settings.from_env()
    bucket = settings.bucket_store()
    imagery = settings.store()
    inbox_prefix = settings.s3_inbox_prefix
    done_prefix = settings.s3_inbox_done_prefix

    if not config_key.startswith(inbox_prefix):
        raise ValueError(
            f"config_key {config_key!r} must lie beneath inbox prefix {inbox_prefix!r}"
        )

    ledger = settings.ops_ledger()
    config_done_key = _done_key(config_key, inbox_prefix, done_prefix)
    resumed_config_from_done = False

    if bucket.exists(config_key):
        raw_yaml = bucket.get(config_key)
    elif bucket.exists(config_done_key):
        # Allow resuming only if an incomplete ingest operation exists for this config
        # (e.g. process crashed after deleting inbox config_key before completing the op).
        raw_yaml = bucket.get_verified(config_done_key)
        resumed_config_from_done = True
    else:
        raise FileNotFoundError(
            f"ingest config {config_key!r} not found in inbox (already ingested or invalid key)"
        )

    parsed = yaml.safe_load(raw_yaml.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"{config_key!r}: YAML config must be a mapping")
    cfg = InboxIngestConfig.model_validate(parsed)

    if cfg.skip:
        logger.info("%s: marked skip=true; skipping ingest", config_key)
        return None

    cfg.validate_ready_for_ingest()
    assert cfg.ffid is not None and cfg.instrument_id is not None

    parts = parse_ffid(cfg.ffid)
    if cfg.site is not None and cfg.site != parts.site:
        raise ValueError(f"{config_key!r}: site {cfg.site!r} disagrees with ffid site {parts.site!r}")
    if cfg.ssid is not None and cfg.ssid != parts.ssid:
        raise ValueError(f"{config_key!r}: ssid {cfg.ssid!r} disagrees with ffid ssid {parts.ssid!r}")
    if cfg.zoom is not None and cfg.zoom != parts.zoom:
        raise ValueError(f"{config_key!r}: zoom {cfg.zoom!r} disagrees with ffid zoom {parts.zoom!r}")
    if cfg.focus_area is not None and cfg.focus_area != parts.focus_area:
        raise ValueError(
            f"{config_key!r}: focus_area {cfg.focus_area!r} disagrees with ffid focus_area {parts.focus_area!r}"
        )

    existing_op = ledger.get_operation(f"{OP_KIND}:{cfg.ffid}")
    resuming_incomplete = (
        existing_op is not None
        and existing_op.status != OperationStatus.COMPLETE
        and existing_op.detail.get("config_key") == config_key
    )
    if resumed_config_from_done and not resuming_incomplete:
        raise FileNotFoundError(
            f"ingest config {config_key!r} not found in inbox (already ingested or invalid key)"
        )

    if not cfg.raw_image_key.startswith(inbox_prefix):
        raise FileNotFoundError(f"raw image {cfg.raw_image_key!r} not found in inbox")
    raw_done_key = _done_key(cfg.raw_image_key, inbox_prefix, done_prefix)
    raw_in_inbox = bucket.exists(cfg.raw_image_key)
    if not raw_in_inbox and not (resuming_incomplete and bucket.exists(raw_done_key)):
        raise FileNotFoundError(f"raw image {cfg.raw_image_key!r} not found in inbox")

    hm_done_key: str | None = None
    hm_in_inbox = False
    if cfg.raw_heightmap_key is not None:
        if not cfg.raw_heightmap_key.startswith(inbox_prefix):
            raise FileNotFoundError(f"raw heightmap {cfg.raw_heightmap_key!r} not found in inbox")
        hm_done_key = _done_key(cfg.raw_heightmap_key, inbox_prefix, done_prefix)
        hm_in_inbox = bucket.exists(cfg.raw_heightmap_key)
        if not hm_in_inbox and not (resuming_incomplete and bucket.exists(hm_done_key)):
            raise FileNotFoundError(f"raw heightmap {cfg.raw_heightmap_key!r} not found in inbox")

    initial_acquired_at = cfg.acquired_at or _s3_last_modified(
        bucket, cfg.raw_image_key if raw_in_inbox else raw_done_key
    )
    if initial_acquired_at.tzinfo is None:
        initial_acquired_at = initial_acquired_at.replace(tzinfo=timezone.utc)

    op = ledger.begin_operation(
        f"{OP_KIND}:{cfg.ffid}",
        kind=OP_KIND,
        target=cfg.ffid,
        detail={
            "revision_id": f"inbox-{uuid.uuid4().hex[:12]}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "acquired_at": initial_acquired_at.isoformat(),
            "config_key": config_key,
        },
    )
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
                    cfg.raw_image_key,
                    tmp_dir / PurePosixPath(cfg.raw_image_key).name,
                    verify=False,
                )
            else:
                raw_img_local = bucket.get_file(
                    raw_done_key,
                    tmp_dir / PurePosixPath(cfg.raw_image_key).name,
                    verify=True,
                )

            raw_hm_local: Path | None = None
            if cfg.raw_heightmap_key is not None:
                if hm_in_inbox:
                    raw_hm_local = bucket.get_file(
                        cfg.raw_heightmap_key,
                        tmp_dir / PurePosixPath(cfg.raw_heightmap_key).name,
                        verify=False,
                    )
                else:
                    assert hm_done_key is not None
                    raw_hm_local = bucket.get_file(
                        hm_done_key,
                        tmp_dir / PurePosixPath(cfg.raw_heightmap_key).name,
                        verify=True,
                    )

            config_local = tmp_dir / PurePosixPath(config_key).name
            config_local.write_bytes(raw_yaml)

            width, height = image_size(raw_img_local)

            # Copy raw files + config to done prefix via immutable check BEFORE deleting anything
            # from inbox and BEFORE registering: any conflict aborts cleanly with inbox intact.
            raw_done_res = bucket.put_immutable_file(raw_done_key, raw_img_local)
            hm_done_res = (
                bucket.put_immutable_file(hm_done_key, raw_hm_local)
                if hm_done_key is not None and raw_hm_local is not None
                else None
            )
            cfg_done_res = bucket.put_immutable_file(
                config_done_key, config_local, content_type="application/yaml"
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
            instrument_id=cfg.instrument_id,
            acquired_at=acquired_at,
            width=width,
            height=height,
            ff_key=fullres_key,
            heightmap_key=hm_key,
            pixel_size_um=cfg.pixel_size_um,
            slide_id=cfg.slide_id,
            ff_original_file=cfg.ff_original_file or PurePosixPath(cfg.raw_image_key).name,
            raw_done_key=raw_done_key,
            raw_done_sha256=raw_done_res.sha256,
            heightmap_done_key=hm_done_key,
            heightmap_done_sha256=hm_done_res.sha256 if hm_done_res else None,
            config_done_key=config_done_key,
            config_done_sha256=cfg_done_res.sha256,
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
        if bucket.head_sha256(config_done_key) != cfg_done_res.sha256:
            raise RuntimeError(f"done object SHA-256 mismatch for {config_done_key!r}")

        if bucket.exists(cfg.raw_image_key):
            bucket.delete(cfg.raw_image_key)
        if cfg.raw_heightmap_key is not None and bucket.exists(cfg.raw_heightmap_key):
            bucket.delete(cfg.raw_heightmap_key)
        if bucket.exists(config_key):
            bucket.delete(config_key)

        ledger.complete_operation(op.op_id)
    except BaseException as error:
        ledger.fail_operation(op.op_id, repr(error)[:500])
        raise

    logger.info(
        "ingested %s from %s; moved raw files and config to %s",
        parts.ffid,
        config_key,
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
def ingest_inbox(config_key: str) -> FullframeProducts | None:
    """Ingest one reviewed per-fullframe inbox config and move its source files to done."""
    return execute_inbox_ingest(config_key)
