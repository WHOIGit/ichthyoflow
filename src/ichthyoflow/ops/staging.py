"""Materialize ``roi_staging/`` products from catalogue recipes (tasks 4.1c, 4a.4, 4b.1, 4b.2).

Staging is a cache: every product is a fixed function of its recipe and the
renderer version, and its key spells the recipe out. Materializing therefore
checks which keys exist (verifying full ``mask-sha256`` metadata for mask
products so 8-hex prefix collisions are never reused), and renders only the
missing ones, reading each fullframe and heightmap at most once per batch
(spec "Materialization is batched by fullframe").

When an FFID's fullframe heightmap has a different shape from its full-resolution
image, ROI heightmap products (both unmasked and masked) are skipped with a
logged error naming the ``ffid`` and both shapes, while chips and mask images
are still rendered (task 4.1c).
"""

from __future__ import annotations

import io
import logging
import tempfile
from pathlib import Path

import numpy as np
from ichthyolith_db.client import IchthyolithImprovClient
from PIL import Image

from ichthyoflow.core import keys
from ichthyoflow.core.fullframe import load_heightmap
from ichthyoflow.core.masks import (
    MaskGeometry,
    render_heightmap_masked,
    render_mask_png,
    render_masked_png,
)
from ichthyoflow.core.rendering import RENDERER_VERSION
from ichthyoflow.schemas.catalogue import S3ObjectRef, entity_id
from ichthyoflow.schemas.staging import (
    MaterializedProduct,
    MaterializeRequest,
    MaterializeResult,
    StagedProduct,
    StagingRecipe,
)
from ichthyoflow.stores.catalogue import get_geometry, require_fullframe
from ichthyoflow.stores.s3 import SHA256_META, ObjectStore

Image.MAX_IMAGE_PIXELS = None
logger = logging.getLogger(__name__)


def staging_key(recipe: StagingRecipe, *, renderer_version: int = RENDERER_VERSION) -> str:
    roi = recipe.roi
    return keys.staging_product(
        roi.identity.site,
        entity_id(roi.identity),
        roi.bbox,
        recipe.product.value,
        mask_sha256=recipe.mask_sha256,
        renderer_version=renderer_version,
    )


def _media_type(product: StagedProduct) -> str:
    if product in (StagedProduct.HEIGHTMAP, StagedProduct.HEIGHTMAP_MASKED):
        return "application/x-npy"
    return "image/png"


def _load_geometries(
    client: IchthyolithImprovClient,
    recipes: list[StagingRecipe],
) -> dict[str, MaskGeometry]:
    geoms: dict[str, MaskGeometry] = {}
    for recipe in recipes:
        if recipe.mask_sha256 is not None and recipe.mask_sha256 not in geoms:
            geom = get_geometry(client, recipe.mask_sha256)
            if geom is None:
                raise LookupError(
                    f"mask_geometry {recipe.mask_sha256!r} is not present in ichthyolith-db"
                )
            geoms[recipe.mask_sha256] = geom
    return geoms


def materialize(
    request: MaterializeRequest,
    store: ObjectStore,
    client: IchthyolithImprovClient,
    *,
    renderer_version: int = RENDERER_VERSION,
) -> MaterializeResult:
    """Materialize missing staged products grouped by ``ffid``."""
    out: list[MaterializedProduct] = []
    skipped: list[StagingRecipe] = []

    for ffid, recipes in request.by_ffid().items():
        existing: dict[str, str] = {}
        missing_fullres: list[StagingRecipe] = []  # CHIP and MASKED
        missing_masks: list[StagingRecipe] = []  # MASK only (needs no fullframe image!)
        missing_heightmaps: list[StagingRecipe] = []  # HEIGHTMAP and HEIGHTMAP_MASKED

        for recipe in recipes:
            key = staging_key(recipe, renderer_version=renderer_version)
            meta = store.head_metadata(key)
            if meta is not None and SHA256_META in meta:
                if recipe.product.requires_mask:
                    if meta.get("mask-sha256") == recipe.mask_sha256:
                        existing[key] = meta[SHA256_META]
                        continue
                    # 8-hex mask_hash prefix collision with a different full mask_sha256:
                    # fall through to render (which will trigger ImmutableKeyConflict on put
                    # instead of silently reusing the wrong mask's product).
                else:
                    existing[key] = meta[SHA256_META]
                    continue

            if recipe.product in (StagedProduct.CHIP, StagedProduct.MASKED):
                missing_fullres.append(recipe)
            elif recipe.product is StagedProduct.MASK:
                missing_masks.append(recipe)
            elif recipe.product in (StagedProduct.HEIGHTMAP, StagedProduct.HEIGHTMAP_MASKED):
                missing_heightmaps.append(recipe)

        rendered: dict[str, str] = {}
        skipped_keys: set[str] = set()

        all_missing = missing_fullres + missing_masks + missing_heightmaps
        if all_missing:
            geoms = _load_geometries(client, all_missing)

            if missing_masks:
                for recipe in missing_masks:
                    assert recipe.mask_sha256 is not None
                    key = staging_key(recipe, renderer_version=renderer_version)
                    png_bytes = render_mask_png(geoms[recipe.mask_sha256], recipe.roi.bbox)
                    rendered[key] = store.put_immutable(
                        key,
                        png_bytes,
                        content_type="image/png",
                        metadata={"mask-sha256": recipe.mask_sha256},
                    ).sha256

            if missing_fullres or missing_heightmaps:
                ff = require_fullframe(client, ffid)
                if missing_fullres:
                    rendered.update(
                        _render_fullres_products(
                            ff.ff_key,
                            missing_fullres,
                            geoms,
                            store,
                            renderer_version=renderer_version,
                        )
                    )
                if missing_heightmaps:
                    hm_rendered, hm_skipped = _render_heightmaps(
                        ffid=ffid,
                        ff_width=ff.width,
                        ff_height=ff.height,
                        heightmap_key=ff.heightmap_key,
                        recipes=missing_heightmaps,
                        geoms=geoms,
                        store=store,
                        renderer_version=renderer_version,
                    )
                    rendered.update(hm_rendered)
                    skipped_keys.update(hm_skipped)

        for recipe in recipes:
            key = staging_key(recipe, renderer_version=renderer_version)
            if key in skipped_keys:
                skipped.append(recipe)
                continue
            was_rendered = key in rendered
            out.append(
                MaterializedProduct(
                    recipe=recipe,
                    rendered=was_rendered,
                    object=S3ObjectRef(
                        bucket=store.bucket,
                        key=key,
                        media_type=_media_type(recipe.product),
                        checksum_sha256=rendered[key] if was_rendered else existing[key],
                    ),
                )
            )
    return MaterializeResult(
        renderer_version=renderer_version,
        products=out,
        skipped=skipped,
    )


def _render_fullres_products(
    ff_key: str,
    recipes: list[StagingRecipe],
    geoms: dict[str, MaskGeometry],
    store: ObjectStore,
    *,
    renderer_version: int,
) -> dict[str, str]:
    """Read the fullframe once and write every missing ``chip.png`` and ``masked.png``."""
    written: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        path = store.get_file(ff_key, Path(tmp) / "fullres.png")
        with Image.open(path) as im:
            im.load()
            for recipe in recipes:
                box = recipe.roi.bbox
                if box.x2 > im.width or box.y2 > im.height:
                    raise ValueError(
                        f"{entity_id(recipe.roi.identity)}: box {box} exceeds {im.width}x{im.height}"
                    )
                crop_im = im.crop((box.x1, box.y1, box.x2, box.y2))
                key = staging_key(recipe, renderer_version=renderer_version)
                if recipe.product is StagedProduct.CHIP:
                    buf = io.BytesIO()
                    crop_im.save(buf, "PNG")
                    written[key] = store.put_immutable(
                        key, buf.getvalue(), content_type="image/png"
                    ).sha256
                else:
                    assert recipe.mask_sha256 is not None
                    masked_bytes = render_masked_png(crop_im, geoms[recipe.mask_sha256], box)
                    written[key] = store.put_immutable(
                        key,
                        masked_bytes,
                        content_type="image/png",
                        metadata={"mask-sha256": recipe.mask_sha256},
                    ).sha256
    return written


def _render_heightmaps(
    *,
    ffid: str,
    ff_width: int,
    ff_height: int,
    heightmap_key: str | None,
    recipes: list[StagingRecipe],
    geoms: dict[str, MaskGeometry],
    store: ObjectStore,
    renderer_version: int,
) -> tuple[dict[str, str], set[str]]:
    """Render missing ROI ``heightmap.npy`` and ``heightmap_masked.npy``; skip on absent/mismatched shape."""
    recipe_keys = {staging_key(r, renderer_version=renderer_version) for r in recipes}
    if heightmap_key is None:
        logger.error(
            "%s: fullframe has no heightmap; skipping %d ROI heightmap products",
            ffid,
            len(recipes),
        )
        return {}, recipe_keys

    written: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        hm_path = store.get_file(heightmap_key, Path(tmp) / "heightmap.npz")
        arr = load_heightmap(hm_path)
        hm_h, hm_w = arr.shape
        if (hm_w, hm_h) != (ff_width, ff_height):
            logger.error(
                "%s: fullframe heightmap shape (%dx%d) differs from fullframe image shape (%dx%d); "
                "skipping %d ROI heightmap products",
                ffid,
                hm_w,
                hm_h,
                ff_width,
                ff_height,
                len(recipes),
            )
            return {}, recipe_keys

        for recipe in recipes:
            box = recipe.roi.bbox
            if box.x2 > hm_w or box.y2 > hm_h:
                raise ValueError(
                    f"{entity_id(recipe.roi.identity)}: box {box} exceeds heightmap {hm_w}x{hm_h}"
                )
            crop = np.ascontiguousarray(arr[box.y1 : box.y2, box.x1 : box.x2], dtype=np.float32)
            metadata: dict[str, str] | None = None
            if recipe.product is StagedProduct.HEIGHTMAP_MASKED:
                assert recipe.mask_sha256 is not None
                crop = render_heightmap_masked(crop, geoms[recipe.mask_sha256], box)
                metadata = {"mask-sha256": recipe.mask_sha256}
            buf = io.BytesIO()
            np.save(buf, crop, allow_pickle=False)
            key = staging_key(recipe, renderer_version=renderer_version)
            written[key] = store.put_immutable(
                key,
                buf.getvalue(),
                content_type="application/x-npy",
                metadata=metadata,
            ).sha256
    return written, set()
