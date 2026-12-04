"""Fullframe product rendering rules (spec: Label Studio WebP, heightmap NPZ, authoritative PNG)."""

import numpy as np
import pytest
from PIL import Image

from ichthyoflow.core.fullframe import (
    image_size,
    write_fullres_png,
    write_heightmap_npz,
    write_labelstudio_webp,
)


def _image(path, size=(301, 201), fmt="PNG"):
    rng = np.random.default_rng(0)
    Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)).save(path, fmt)
    return path


def test_labelstudio_rendition_halves_and_rounds_down(tmp_path):
    src = _image(tmp_path / "ff.png", (301, 201))
    assert write_labelstudio_webp(src, tmp_path / "ls.webp") == (150, 100)
    with Image.open(tmp_path / "ls.webp") as im:
        assert (im.format, im.size) == ("WEBP", (150, 100))


def test_png_source_is_stored_byte_for_byte(tmp_path):
    src = _image(tmp_path / "ff.png")
    assert write_fullres_png(src, tmp_path / "out.png") == src
    assert not (tmp_path / "out.png").exists()


def test_tiff_source_is_converted_losslessly(tmp_path):
    src = _image(tmp_path / "ff.tif", fmt="TIFF")
    out = write_fullres_png(src, tmp_path / "out.png")
    with Image.open(src) as a, Image.open(out) as b:
        assert b.format == "PNG" and np.array_equal(np.asarray(a), np.asarray(b))
    assert image_size(out) == (301, 201)


def test_heightmap_npz_is_bit_identical(tmp_path):
    h = np.random.default_rng(1).normal(size=(21, 33)).astype(np.float32)
    h[-2:, :] = -1.0
    h[0, 0] = np.float32(-0.0)  # bit-level, not just numeric, equality
    np.save(tmp_path / "h.npy", h)
    assert write_heightmap_npz(tmp_path / "h.npy", tmp_path / "h.heightmap.npz") == (33, 21)
    with np.load(tmp_path / "h.heightmap.npz") as z:
        assert list(z.keys()) == ["heightmap"]
        assert np.array_equal(z["heightmap"].view(np.uint32), h.view(np.uint32))


def test_heightmap_must_be_2d_float32(tmp_path):
    np.save(tmp_path / "h.npy", np.zeros((4, 4), dtype=np.float64))
    with pytest.raises(ValueError, match="float32"):
        write_heightmap_npz(tmp_path / "h.npy", tmp_path / "h.npz")


def test_npz_source_is_accepted_and_restandardized(tmp_path):
    h = np.random.default_rng(2).normal(size=(9, 7)).astype(np.float32)
    np.savez(tmp_path / "src.npz", heightmap=h)  # e.g. a heightmap already packaged on VAST
    assert write_heightmap_npz(tmp_path / "src.npz", tmp_path / "out.heightmap.npz") == (7, 9)
    with np.load(tmp_path / "out.heightmap.npz") as z:
        assert np.array_equal(z["heightmap"].view(np.uint32), h.view(np.uint32))


def test_npz_with_several_arrays_is_refused(tmp_path):
    np.savez(tmp_path / "src.npz", a=np.zeros((2, 2), np.float32), b=np.zeros((2, 2), np.float32))
    with pytest.raises(ValueError, match="one array"):
        write_heightmap_npz(tmp_path / "src.npz", tmp_path / "out.npz")


def test_csv_heightmap_converts_to_float32_npz_preserving_no_data(tmp_path):
    csv_path = tmp_path / "h.csv"
    csv_path.write_text("-1.000,12.500,412.375\n0.000,-1.000,100.000\n")
    assert write_heightmap_npz(csv_path, tmp_path / "out.heightmap.npz") == (3, 2)
    with np.load(tmp_path / "out.heightmap.npz") as z:
        arr = z["heightmap"]
        assert arr.dtype == np.float32 and arr.shape == (2, 3)
        assert float(arr[0, 0]) == -1.0 and float(arr[0, 2]) == pytest.approx(412.375)
