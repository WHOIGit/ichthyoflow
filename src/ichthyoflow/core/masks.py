"""Mask geometry: compressed COCO RLE over the tight fullframe box (the mbox),
and the mask identity derived from it.

Spec: mask-geometry-contracts. Geometry never refers to an ROI crop, so editing
an ROI's box cannot change a mask's identity. Products for a crop (mask.png,
masked.png, heightmaps) are rendered from this geometry elsewhere.
"""

from __future__ import annotations

import hashlib
import io
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
import pycocotools.mask as coco
from PIL import Image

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


def from_png(
    ffid: str,
    source: str | os.PathLike[str] | bytes,
    *,
    origin: tuple[int, int] = (0, 0),
) -> MaskGeometry:
    """Normalize a PNG mask (file path or bytes) to tight geometry.

    For RGBA/LA images the alpha channel defines set pixels (``alpha > 0``);
    for grayscale/RGB images any non-zero channel pixel counts as set.
    """
    stream: Any = io.BytesIO(source) if isinstance(source, (bytes, bytearray, memoryview)) else Path(source)
    with Image.open(stream) as im:
        im.load()
        arr = np.asarray(im)
    if arr.ndim == 2:
        bitmap = arr > 0
    elif arr.ndim == 3 and arr.shape[2] in (2, 4):
        bitmap = arr[..., -1] > 0
    elif arr.ndim == 3:
        bitmap = arr.any(axis=2)
    else:
        raise ValueError(f"unsupported PNG mask shape: {arr.shape}")
    return from_bitmap(ffid, bitmap, origin=origin)


def from_coco_polygons(
    ffid: str,
    polygons: Sequence[Sequence[float]],
    *,
    height: int,
    width: int,
    origin: tuple[int, int] = (0, 0),
) -> MaskGeometry:
    """Rasterize one or more COCO polygons with pycocotools and merge into tight geometry."""
    if not polygons:
        raise ValueError("mask is empty")
    poly_lists = [list(poly) for poly in polygons]
    rles = coco.frPyObjects(poly_lists, int(height), int(width))
    merged = coco.merge(rles) if isinstance(rles, list) else rles
    return from_coco_rle(ffid, merged, origin=origin)


def from_coco_segmentation(
    ffid: str,
    segmentation: Mapping[str, Any] | Sequence[Any],
    *,
    height: int | None = None,
    width: int | None = None,
    origin: tuple[int, int] = (0, 0),
) -> MaskGeometry:
    """Normalize any COCO segmentation (single RLE, list of RLEs, or list of polygons)."""
    if isinstance(segmentation, Mapping):
        return from_coco_rle(ffid, segmentation, origin=origin)
    items = list(segmentation)
    if not items:
        raise ValueError("mask is empty")
    if isinstance(items[0], Mapping):
        rles = []
        for item in items:
            h, w = (int(v) for v in item["size"])
            counts = item["counts"]
            if isinstance(counts, list):
                rles.append(coco.frPyObjects({"size": [h, w], "counts": counts}, h, w))
            else:
                rles.append(
                    {"size": [h, w], "counts": counts.encode("ascii") if isinstance(counts, str) else counts}
                )
        return from_coco_rle(ffid, coco.merge(rles), origin=origin)
    if height is None or width is None:
        raise ValueError("COCO polygon segmentation requires height and width")
    return from_coco_polygons(ffid, items, height=height, width=width, origin=origin)


# --- Label Studio brush RLE (row-major RGBA bit-packed RLE) -------------------


class _BitReader:
    def __init__(self, data: Sequence[int]) -> None:
        self._bits = "".join(f"{int(b) & 0xFF:08b}" for b in data)
        self._pos = 0

    def read(self, n: int) -> int:
        chunk = self._bits[self._pos : self._pos + n]
        if len(chunk) < n:
            raise ValueError("unexpected end of Label Studio brush RLE stream")
        self._pos += n
        return int(chunk, 2)


def decode_labelstudio_brush(rle: Sequence[int], *, height: int, width: int) -> np.ndarray:
    """Decode Label Studio brush RLE into a 2-D bool bitmap of shape ``(height, width)``."""
    reader = _BitReader(rle)
    num = reader.read(32)
    expected_len = int(height) * int(width) * 4
    if num != expected_len:
        raise ValueError(
            f"Label Studio brush RLE length {num} does not match {width}x{height}x4 ({expected_len})"
        )
    word_size = reader.read(5) + 1
    rle_sizes = [reader.read(4) + 1 for _ in range(4)]

    out = np.zeros(num, dtype=np.uint8)
    idx = 0
    while idx < num:
        flag = reader.read(1)
        run_len = 1 + reader.read(rle_sizes[reader.read(2)])
        j = min(idx + run_len, num)
        if flag:
            val = reader.read(word_size)
            out[idx:j] = val
        else:
            for k in range(idx, j):
                out[k] = reader.read(word_size)
        idx = j

    rgba = out.reshape((int(height), int(width), 4))
    return rgba[..., 3] > 0


def encode_labelstudio_brush(bitmap: np.ndarray) -> list[int]:
    """Encode a 2-D bool bitmap into Label Studio's row-major RGBA brush RLE byte list."""
    arr = np.asarray(bitmap, dtype=bool)
    if arr.ndim != 2:
        raise ValueError(f"bitmap must be 2-D, got shape {arr.shape}")
    h, w = arr.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[arr] = 255
    flat = rgba.reshape(-1)
    num = int(flat.size)

    # Emit standard LS brush header: num (32b), word_size-1=7 (5b), 4 run bit-widths (4b each).
    rle_sizes = (3, 4, 8, 16)
    bits: list[str] = [f"{num:032b}", f"{7:05b}"]
    for sz in rle_sizes:
        bits.append(f"{sz - 1:04b}")

    idx = 0
    while idx < num:
        val = int(flat[idx])
        run = 1
        while idx + run < num and int(flat[idx + run]) == val and run < (1 << rle_sizes[-1]):
            run += 1
        size_idx = next(i for i, sz in enumerate(rle_sizes) if run - 1 < (1 << sz))
        bits.append("1")
        bits.append(f"{size_idx:02b}")
        bits.append(f"{run - 1:0{rle_sizes[size_idx]}b}")
        bits.append(f"{val:08b}")
        idx += run

    bitstr = "".join(bits)
    rem = len(bitstr) % 8
    if rem:
        bitstr += "0" * (8 - rem)
    return [int(bitstr[i : i + 8], 2) for i in range(0, len(bitstr), 8)]


def from_labelstudio_brush(
    ffid: str,
    rle: Sequence[int],
    *,
    height: int,
    width: int,
    origin: tuple[int, int] = (0, 0),
    expected_fullframe_scale: tuple[int, int] | None = None,
) -> MaskGeometry:
    """Normalize a Label Studio brush RLE into fullframe-anchored COCO geometry.

    When ``expected_fullframe_scale`` is supplied as ``(expected_w, expected_h)``,
    a mismatched (e.g. downsampled) task image size is rejected.
    """
    if expected_fullframe_scale is not None and (int(width), int(height)) != expected_fullframe_scale:
        raise ValueError(
            f"Label Studio mask task image size {(width, height)} does not match "
            f"1:1 full-resolution size {expected_fullframe_scale}"
        )
    bitmap = decode_labelstudio_brush(rle, height=height, width=width)
    return from_bitmap(ffid, bitmap, origin=origin)


# --- Mask-derived crop product rendering (task 4a.4) --------------------------


def render_mask_crop(geometry: MaskGeometry, crop: BoundingBox) -> np.ndarray:
    """Project ``geometry`` onto ``crop`` by shifting ``(mbox.x1 - crop.x1, mbox.y1 - crop.y1)``
    and clipping out-of-crop pixels. Returns a bool array of shape ``(crop_h, crop_w)``.
    """
    crop_w = crop.x2 - crop.x1
    crop_h = crop.y2 - crop.y1
    out = np.zeros((crop_h, crop_w), dtype=bool)

    ix1 = max(crop.x1, geometry.mbox.x1)
    iy1 = max(crop.y1, geometry.mbox.y1)
    ix2 = min(crop.x2, geometry.mbox.x2)
    iy2 = min(crop.y2, geometry.mbox.y2)
    if ix2 <= ix1 or iy2 <= iy1:
        return out

    decoded = geometry.decode()
    src_slice = decoded[
        iy1 - geometry.mbox.y1 : iy2 - geometry.mbox.y1,
        ix1 - geometry.mbox.x1 : ix2 - geometry.mbox.x1,
    ]
    out[iy1 - crop.y1 : iy2 - crop.y1, ix1 - crop.x1 : ix2 - crop.x1] = src_slice
    return out


def render_mask_png(geometry: MaskGeometry, crop: BoundingBox) -> bytes:
    """Render an 8-bit grayscale ``mask.png`` (0 background, 255 foreground) for ``crop``."""
    mask = render_mask_crop(geometry, crop)
    im = Image.fromarray(mask.astype(np.uint8) * 255, mode="L")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def render_masked_png(crop_image: Image.Image, geometry: MaskGeometry, crop: BoundingBox) -> bytes:
    """Render an RGBA ``masked.png`` cutout of ``crop_image`` masked by ``geometry``."""
    mask = render_mask_crop(geometry, crop)
    expected = (crop.x2 - crop.x1, crop.y2 - crop.y1)
    if crop_image.size != expected:
        raise ValueError(f"crop_image size {crop_image.size} does not match crop {expected}")
    rgb = np.asarray(crop_image.convert("RGB"), dtype=np.uint8)
    rgba = np.zeros((expected[1], expected[0], 4), dtype=np.uint8)
    rgba[mask, :3] = rgb[mask]
    rgba[mask, 3] = 255
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, "PNG")
    return buf.getvalue()


def render_heightmap_masked(hm_crop: np.ndarray, geometry: MaskGeometry, crop: BoundingBox) -> np.ndarray:
    """Apply ``geometry`` to a float32 heightmap crop, setting outside-mask pixels to ``-1.0``."""
    mask = render_mask_crop(geometry, crop)
    arr = np.asarray(hm_crop, dtype=np.float32)
    if arr.shape != mask.shape:
        raise ValueError(f"heightmap crop shape {arr.shape} does not match mask shape {mask.shape}")
    out = np.full(arr.shape, -1.0, dtype=np.float32)
    out[mask] = arr[mask]
    return out
