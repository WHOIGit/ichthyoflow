"""Box encodings and margin crop rules shared by catalogue, staging, and publication."""

from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP

from ichthyolith_db.ids import BoundingBox, decode_roi_coords, encode_roi_coords
from ichthyolith_db.records import MarginMode, ResolvedMargin

__all__ = [
    "BoundingBox",
    "MarginMode",
    "ResolvedMargin",
    "canonical_crop_avg10",
    "decode_roi_coords",
    "encode_roi_coords",
    "resolve_margin_crop",
    "resolve_margin_pixels",
]


def resolve_margin_pixels(
    margin: int | float,
    margin_mode: MarginMode | str,
    *,
    box: BoundingBox | None = None,
    mbox: BoundingBox | None = None,
) -> int:
    """Resolve ``(margin, margin_mode)`` to whole pixels per side (halves rounded up).

    - ``pixels``: whole non-negative integer; fractional floats are rejected.
    - ``box_hwavg_fraction``: ``q = round_half_up(f * (w + h) / 4)`` using ``box``.
    - ``mask_hwavg_fraction``: ``q = round_half_up(f * (w_m + h_m) / 4)`` using ``mbox``.
    """
    if isinstance(margin, bool) or not isinstance(margin, (int, float)):
        raise ValueError(f"margin must be a finite number, got {type(margin).__name__}")
    if not math.isfinite(margin) or margin < 0:
        raise ValueError(f"margin must be finite and >= 0, got {margin!r}")

    mode = MarginMode(margin_mode)
    if mode is MarginMode.PIXELS:
        if float(margin) != int(margin):
            raise ValueError(f"pixels margin_mode requires a whole-number margin, got {margin!r}")
        return int(margin)

    ref_box = box if mode is MarginMode.BOX_HWAVG_FRACTION else mbox
    if ref_box is None:
        needed = "box" if mode is MarginMode.BOX_HWAVG_FRACTION else "mbox"
        raise ValueError(f"{mode.value} margin_mode requires {needed}")

    exact = Decimal(str(margin)) * Decimal(ref_box.width + ref_box.height) / Decimal(4)
    return int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def resolve_margin_crop(
    box: BoundingBox,
    frame_width: int,
    frame_height: int,
    *,
    margin: int | float = 0.1,
    margin_mode: MarginMode | str = MarginMode.BOX_HWAVG_FRACTION,
    mbox: BoundingBox | None = None,
) -> tuple[BoundingBox, ResolvedMargin]:
    """Grow an ROI box (or verified mask ``mbox``) by a margin and clip to the fullframe.

    Returns ``(final_crop_box, resolved_margin)`` where ``resolved_margin`` records the
    actual per-side pixel padding applied after clipping to ``[0, frame_width] x [0, frame_height]``.
    """
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError(f"frame dimensions must be positive, got {frame_width}x{frame_height}")
    mode = MarginMode(margin_mode)
    base = mbox if mode is MarginMode.MASK_HWAVG_FRACTION else box
    if base is None:
        raise ValueError("mask_hwavg_fraction requires mbox")
    if base.x2 > frame_width or base.y2 > frame_height:
        raise ValueError(f"box {base} lies outside a {frame_width}x{frame_height} fullframe")

    q = resolve_margin_pixels(margin, mode, box=box, mbox=mbox)
    x1 = max(0, base.x1 - q)
    y1 = max(0, base.y1 - q)
    x2 = min(frame_width, base.x2 + q)
    y2 = min(frame_height, base.y2 + q)
    crop = BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)
    resolved = ResolvedMargin(
        top=base.y1 - y1,
        right=x2 - base.x2,
        bottom=y2 - base.y2,
        left=base.x1 - x1,
    )
    return crop, resolved


def canonical_crop_avg10(box: BoundingBox, frame_width: int, frame_height: int) -> BoundingBox:
    """Default canonical crop: ``margin=0.1``, ``margin_mode=box_hwavg_fraction``."""
    crop, _ = resolve_margin_crop(
        box,
        frame_width,
        frame_height,
        margin=0.1,
        margin_mode=MarginMode.BOX_HWAVG_FRACTION,
    )
    return crop
