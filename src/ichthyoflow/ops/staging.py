"""Materialize `roi_staging/` products from catalogue recipes (task 4b.2).

Staging is a cache: every product is a fixed function of its recipe and the
renderer version, and its key spells the recipe out. Materializing therefore
checks which keys exist, and renders only the missing ones, reading each
fullframe once per batch (spec "Materialization is batched by fullframe").

Only chips are implemented so far; mask and heightmap products follow with
the mask flow.
"""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

from PIL import Image

from ichthyoflow.core import keys
from ichthyoflow.core.rendering import RENDERER_VERSION
from ichthyoflow.schemas.catalogue import S3ObjectRef
from ichthyoflow.schemas.staging import (
    MaterializedProduct,
    MaterializeRequest,
    MaterializeResult,
    StagedProduct,
    StagingRecipe,
)
from ichthyoflow.stores.registry import Registry
from ichthyoflow.stores.s3 import ObjectStore

Image.MAX_IMAGE_PIXELS = None


def staging_key(recipe: StagingRecipe, *, renderer_version: int = RENDERER_VERSION) -> str:
    roi = recipe.roi
    return keys.staging_product(roi.identity.site, roi.identity.roiid, roi.bbox, recipe.product.value,
                                mask_sha256=recipe.mask_sha256, renderer_version=renderer_version)


def materialize(request: MaterializeRequest, store: ObjectStore, registry: Registry) -> MaterializeResult:
    out: list[MaterializedProduct] = []
    for ffid, recipes in request.by_ffid().items():
        unsupported = {r.product for r in recipes} - {StagedProduct.CHIP}
        if unsupported:
            raise NotImplementedError(f"staged products not implemented yet: {sorted(unsupported)}")
        existing: dict[str, str] = {}
        missing: list[StagingRecipe] = []
        for recipe in recipes:
            sha = store.head_sha256(staging_key(recipe))
            if sha is None:
                missing.append(recipe)
            else:
                existing[staging_key(recipe)] = sha
        rendered: dict[str, str] = {}
        if missing:
            rendered = _render_chips(ffid, missing, store, registry)
        for recipe in recipes:
            key = staging_key(recipe)
            was_rendered = key in rendered
            out.append(MaterializedProduct(
                recipe=recipe, rendered=was_rendered,
                object=S3ObjectRef(bucket=store.bucket, key=key, media_type="image/png",
                                   checksum_sha256=rendered[key] if was_rendered else existing[key]),
            ))
    return MaterializeResult(products=out)


def _render_chips(ffid: str, recipes: list[StagingRecipe], store: ObjectStore, registry: Registry) -> dict[str, str]:
    """Read the fullframe once and write every missing chip; returns key -> sha256."""
    ff = registry.require_fullframe(ffid)
    written: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        path = store.get_file(ff.ff_key, Path(tmp) / "fullres.png")
        with Image.open(path) as im:
            im.load()
            for recipe in recipes:
                box = recipe.roi.bbox
                if box.x2 > im.width or box.y2 > im.height:
                    raise ValueError(f"{recipe.roi.identity.roiid}: box {box} exceeds {im.width}x{im.height}")
                buf = io.BytesIO()
                im.crop((box.x1, box.y1, box.x2, box.y2)).save(buf, "PNG")
                key = staging_key(recipe)
                written[key] = store.put_immutable(key, buf.getvalue(), content_type="image/png").sha256
    return written
