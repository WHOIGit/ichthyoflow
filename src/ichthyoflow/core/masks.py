"""Mask geometry: compressed COCO RLE over the tight fullframe box (the mbox),
and the mask identity derived from it.

Spec: mask-geometry-contracts. Geometry never refers to an ROI crop, so editing
an ROI's box cannot change a mask's identity. Products for a crop (mask.png,
masked.png, heightmaps) are rendered from this geometry elsewhere.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np
import pycocotools.mask as coco

from ichthyoflow.schemas.catalogue import BoundingBox

ENCODING = "coco_rle:v1"


def mask_sha256(ffid: str, mbox: BoundingBox, rle: str) -> str:
    """SHA-256 of ``coco_rle:v1|{ffid}|{x1}|{y1}|{x2}|{y2}|{rle}``."""
    canonical = f"{ENCODING}|{ffid}|{mbox.x1}|{mbox.y1}|{mbox.x2}|{mbox.y2}|{rle}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _encode(bitmap: np.ndarray) -> str:
    # pycocotools wants column-major uint8; counts come back as ASCII bytes
    return coco.encode(np.asfortranarray(bitmap.astype(np.uint8)))["counts"].decode("ascii")


def _decode(rle: str, height: int, width: int) -> np.ndarray:
    return coco.decode({"size": [height, width], "counts": rle.encode("ascii")}).astype(bool)


@dataclass(frozen=True)
class MaskGeometry:
    """One mask as stored in the `mask_geometry` table.

    Construction validates the stored form: `rle` must decode to a bitmap of
    the mbox's size, be tight (set pixels on every edge), and be the canonical
    compressed string for that bitmap. Equal geometries compare equal.
    """

    ffid: str
    mbox: BoundingBox
    rle: str

    def __post_init__(self) -> None:
        if not isinstance(self.rle, str):
            raise ValueError("rle must be the compressed COCO RLE string")
        try:
            bitmap = _decode(self.rle, self.height, self.width)
        except Exception as error:  # pycocotools raises bare Exceptions on bad counts
            raise ValueError(f"rle does not decode at size {self.height}x{self.width}: {error}") from error
        if int(bitmap.sum()) == 0:
            raise ValueError("mask is empty")
        if not (bitmap[0].any() and bitmap[-1].any() and bitmap[:, 0].any() and bitmap[:, -1].any()):
            raise ValueError("mbox is not tight around the mask")
        if _encode(bitmap) != self.rle:
            raise ValueError("rle is not in canonical compressed form")

    @property
    def height(self) -> int:
        return self.mbox.y2 - self.mbox.y1

    @property
    def width(self) -> int:
        return self.mbox.x2 - self.mbox.x1

    def decode(self) -> np.ndarray:
        """The bitmap over the mbox, shape (height, width), dtype bool."""
        return _decode(self.rle, self.height, self.width)

    @cached_property
    def mask_sha256(self) -> str:
        return mask_sha256(self.ffid, self.mbox, self.rle)

    @property
    def mask_hash(self) -> str:
        return self.mask_sha256[:8]

    @cached_property
    def area_px(self) -> int:
        return int(coco.area({"size": [self.height, self.width], "counts": self.rle.encode("ascii")}))


def from_bitmap(ffid: str, bitmap: np.ndarray, *, origin: tuple[int, int] = (0, 0)) -> MaskGeometry:
    """Geometry of a 2-D bitmap whose pixel [0, 0] sits at fullframe (x, y) = `origin`.

    Any nonzero value counts as set. The bitmap may have empty margins; the
    result is cropped to the tight box. An empty bitmap is rejected.
    """
    bitmap = np.asarray(bitmap)
    if bitmap.ndim != 2:
        raise ValueError(f"mask bitmap must be 2-D, got shape {bitmap.shape}")
    x0, y0 = origin
    if x0 < 0 or y0 < 0:
        raise ValueError("origin must be inside the fullframe")
    set_pixels = bitmap != 0
    rows = np.flatnonzero(set_pixels.any(axis=1))
    cols = np.flatnonzero(set_pixels.any(axis=0))
    if rows.size == 0:
        raise ValueError("mask is empty")
    r1, r2, c1, c2 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    mbox = BoundingBox(x1=x0 + int(c1), y1=y0 + int(r1), x2=x0 + int(c2), y2=y0 + int(r2))
    return MaskGeometry(ffid=ffid, mbox=mbox, rle=_encode(set_pixels[r1:r2, c1:c2]))


def from_coco_rle(ffid: str, rle: Mapping[str, Any], *, origin: tuple[int, int] = (0, 0)) -> MaskGeometry:
    """Normalize a COCO RLE (compressed str/bytes or integer-list `counts`, over
    any frame whose top-left sits at fullframe `origin`) to tight geometry."""
    height, width = (int(v) for v in rle["size"])
    counts = rle["counts"]
    if isinstance(counts, list):
        compressed = coco.frPyObjects({"size": [height, width], "counts": counts}, height, width)
    else:
        compressed = {"size": [height, width], "counts": counts.encode("ascii") if isinstance(counts, str) else counts}
    return from_bitmap(ffid, coco.decode(compressed), origin=origin)
