"""Fullframe product rendering: pure file-to-file functions, no storage or Prefect.

Rules (spec, pipeline-data-contracts):
- `fullframe_fullres/{site}/{ffid}.png` is the authoritative image. A PNG source
  is stored byte-for-byte; any other format is converted losslessly to PNG.
- `fullframe_labelstudio/{site}/{ffid}.labelstudio.webp`: half width and height
  (rounded down), Lanczos, lossy WebP quality 90 (encoder effort 6), ICC kept.
- `fullframe_heightmaps/{site}/{ffid}.heightmap.npz`: compressed NPZ with one
  2-D float32 array `heightmap`, bit-identical to the instrument export
  (-1 = no data). Sources may be `.npy` or `.npz`; output is always this NPZ.
  Its grid may differ from the image's; consumers compare shapes.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None  # fullframes reach ~23k x 23k pixels

LABELSTUDIO_QUALITY = 90
LABELSTUDIO_METHOD = 6


def image_size(path: str | os.PathLike) -> tuple[int, int]:
    """(width, height) from the image header, without decoding pixels."""
    with Image.open(path) as im:
        return im.width, im.height


def is_png(path: str | os.PathLike) -> bool:
    with Image.open(path) as im:
        return im.format == "PNG"


def write_fullres_png(src: str | os.PathLike, dst: str | os.PathLike) -> Path:
    """The file to store as `fullframe_fullres`: `src` itself if it is a PNG, else a lossless PNG at `dst`."""
    if is_png(src):
        return Path(src)
    with Image.open(src) as im:
        im.load()
        icc = im.info.get("icc_profile")
        _atomic_save(im, dst, "PNG", **({"icc_profile": icc} if icc else {}))
    return Path(dst)


def write_labelstudio_webp(src: str | os.PathLike, dst: str | os.PathLike) -> tuple[int, int]:
    """Render the Label Studio rendition; returns its (width, height)."""
    with Image.open(src) as im:
        im.load()
        icc = im.info.get("icc_profile")
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
        size = (im.width // 2, im.height // 2)
        small = im.resize(size, Image.Resampling.LANCZOS)
    _atomic_save(small, dst, "WEBP", quality=LABELSTUDIO_QUALITY, method=LABELSTUDIO_METHOD,
                 **({"icc_profile": icc} if icc else {}))
    return size


def load_heightmap(src: str | os.PathLike) -> np.ndarray:
    """Read a heightmap source: a Keyence ``.csv``, ``.npy``, or an ``.npz`` holding one array (``heightmap``)."""
    src_path = Path(src)
    if src_path.suffix.lower() == ".csv":
        arr = np.loadtxt(src_path, delimiter=",", dtype=np.float32, ndmin=2)
        return np.ascontiguousarray(arr, dtype=np.float32)
    loaded = np.load(src_path, allow_pickle=False)
    if isinstance(loaded, np.lib.npyio.NpzFile):
        with loaded:
            names = list(loaded.keys())
            if names == ["heightmap"] or len(names) == 1:
                return loaded[names[0]]
            raise ValueError(f"{src}: NPZ must hold one array (preferably 'heightmap'), found {names}")
    return loaded


def write_heightmap_npz(src: str | os.PathLike, dst: str | os.PathLike) -> tuple[int, int]:
    """Package a heightmap source (`.npy` or `.npz`) as the standard NPZ; returns its (width, height).

    Output is always a compressed NPZ with one 2-D float32 array `heightmap`.
    The written file is reloaded and compared bit for bit before it is kept.
    """
    array = load_heightmap(src)
    if array.dtype != np.float32 or array.ndim != 2:
        raise ValueError(f"{src}: expected a 2-D float32 heightmap, got {array.dtype} {array.shape}")
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part.npz")  # savez appends .npz unless the name ends with it
    np.savez_compressed(tmp, heightmap=array)
    with np.load(tmp) as reloaded:
        if not np.array_equal(reloaded["heightmap"].view(np.uint32), array.view(np.uint32)):
            tmp.unlink()
            raise RuntimeError(f"{src}: heightmap NPZ round trip is not bit-identical")
    os.replace(tmp, dst)
    return array.shape[1], array.shape[0]


def _atomic_save(im: Image.Image, dst: str | os.PathLike, fmt: str, **params) -> None:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    im.save(tmp, fmt, **params)
    os.replace(tmp, dst)
