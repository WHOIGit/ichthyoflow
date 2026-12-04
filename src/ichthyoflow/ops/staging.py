"""Materialize ``roi_staging/`` products from catalogue recipes (tasks 4.1c, 4b.2).

Staging is a cache: every product is a fixed function of its recipe and the
renderer version, and its key spells the recipe out. Materializing therefore
checks which keys exist, and renders only the missing ones, reading each
fullframe once per batch (spec "Materialization is batched by fullframe").

When an FFID's fullframe heightmap has a different shape from its full-resolution
image, ROI heightmap products are skipped with a logged error naming the ``ffid``
and both shapes, while chips and other products are still rendered (task 4.1c).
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
from ichthyoflow.core.rendering import RENDERER_VERSION
from ichthyoflow.schemas.catalogue import S3ObjectRef, entity_id
from ichthyoflow.schemas.staging import (
    MaterializedProduct,
    MaterializeRequest,
    MaterializeResult,
    StagedProduct,
    StagingRecipe,
)
from ichthyoflow.stores.catalogue import require_fullframe
from ichthyoflow.stores.s3 import ObjectStore

Image.MAX_IMAGE_PIXELS = None
logger = logging.getLogger(__name__)

_SUPPORTED_PRODUCTS = frozenset({StagedProduct.CHIP, StagedProduct.HEIGHTMAP})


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
        unsupported = {r.product for r in recipes} - _SUPPORTED_PRODUCTS
        if unsupported:
            raise NotImplementedError(f"staged products not implemented yet: {sorted(unsupported)}")

        existing: dict[str, str] = {}
        missing_chips: list[StagingRecipe] = []
        missing_heightmaps: list[StagingRecipe] = []
        for recipe in recipes:
            key = staging_key(recipe, renderer_version=renderer_version)
            sha = store.head_sha256(key)
            if sha is not None:
                existing[key] = sha
            elif recipe.product is StagedProduct.CHIP:
                missing_chips.append(recipe)
            elif recipe.product is StagedProduct.HEIGHTMAP:
                missing_heightmaps.append(recipe)

        rendered: dict[str, str] = {}
        skipped_keys: set[str] = set()

        if missing_chips or missing_heightmaps:
            ff = require_fullframe(client, ffid)
            if missing_chips:
                rendered.update(
                    _render_chips(ff.ff_key, missing_chips, store, renderer_version=renderer_version)
                )
            if missing_heightmaps:
                hm_rendered, hm_skipped = _render_heightmaps(
                    ffid=ffid,
                    ff_width=ff.width,
                    ff_height=ff.height,
                    heightmap_key=ff.heightmap_key,
                    recipes=missing_heightmaps,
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
    return MaterializeResult(products=out, skipped=skipped)


def _render_chips(
    ff_key: str,
    recipes: list[StagingRecipe],
    store: ObjectStore,
    *,
    renderer_version: int,
) -> dict[str, str]:
    """Read the fullframe once and write every missing chip; returns key -> sha256."""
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
                buf = io.BytesIO()
                im.crop((box.x1, box.y1, box.x2, box.y2)).save(buf, "PNG")
                key = staging_key(recipe, renderer_version=renderer_version)
                written[key] = store.put_immutable(key, buf.getvalue(), content_type="image/png").sha256
    return written


def _render_heightmaps(
    *,
    ffid: str,
    ff_width: int,
    ff_height: int,
    heightmap_key: str | None,
    recipes: list[StagingRecipe],
    store: ObjectStore,
    renderer_version: int,
) -> tuple[dict[str, str], set[str]]:
    """Render missing unmasked ROI ``heightmap.npy`` files; skip on absent or mismatched shape."""
    recipe_keys = {staging_key(r, renderer_version=renderer_version) for r in recipes}
    if heightmap_key is None:
        logger.error("%s: fullframe has no heightmap; skipping %d ROI heightmap products", ffid, len(recipes))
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
            buf = io.BytesIO()
            np.save(buf, crop, allow_pickle=False)
            key = staging_key(recipe, renderer_version=renderer_version)
            written[key] = store.put_immutable(
                key, buf.getvalue(), content_type="application/x-npy"
            ).sha256
    return written, set()
