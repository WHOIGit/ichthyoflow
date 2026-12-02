"""Box encodings and crop rules shared by catalogue, staging, and publication."""

from __future__ import annotations

import re

from ichthyoflow.schemas.catalogue import BoundingBox

_MAX_COORD = 0xFFFF
_ROI_COORDS = re.compile(r"^[0-9a-f]{16}$")


def encode_roi_coords(box: BoundingBox) -> str:
    """``(x1, y1, x2, y2)`` as four zero-padded 4-digit lowercase hex values."""
    values = (box.x1, box.y1, box.x2, box.y2)
    if max(values) > _MAX_COORD:
        raise ValueError(f"coordinate exceeds {_MAX_COORD:#x}: {values}")
    return "".join(f"{v:04x}" for v in values)


def decode_roi_coords(coords: str) -> BoundingBox:
    """Inverse of :func:`encode_roi_coords`; rejects malformed or zero-area values."""
    if not _ROI_COORDS.match(coords):
        raise ValueError(f"roi_coords must be 16 lowercase hex digits: {coords!r}")
    x1, y1, x2, y2 = (int(coords[i : i + 4], 16) for i in range(0, 16, 4))
    return BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)  # validates positive extent


def canonical_crop_avg10(box: BoundingBox, frame_width: int, frame_height: int) -> BoundingBox:
    """The ``avg10`` canonical crop: grow each side by ``q = (0.1w + 0.1h) / 4``.

    ``q`` is rounded to the nearest pixel with halves up, then the crop is
    clipped to the fullframe. ``q = (w + h) / 40``, so integer arithmetic
    ``(w + h + 20) // 40`` gives round-half-up exactly, with no float error.
    """
    if box.x2 > frame_width or box.y2 > frame_height:
        raise ValueError(f"box {box} lies outside a {frame_width}x{frame_height} fullframe")
    w, h = box.x2 - box.x1, box.y2 - box.y1
    q = (w + h + 20) // 40
    return BoundingBox(
        x1=max(0, box.x1 - q),
        y1=max(0, box.y1 - q),
        x2=min(frame_width, box.x2 + q),
        y2=min(frame_height, box.y2 + q),
    )
