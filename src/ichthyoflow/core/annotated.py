"""`fullframe_annotated` rendering: a quarter-size review picture of an FFID's current ROIs.

Rules (spec "Annotated fullframes are derived review renditions"):
- the full-resolution image at 1/4 width and height (rounded down), Lanczos,
  JPEG quality 90 without chroma subsampling;
- per ROI, drawn after resampling in its class colour:
  * the canonical cut (avg10 padded crop): solid line, labelled `{n:03}-{C}`
    outside its top-left corner (`DRAFT-{C}` for an unnumbered draft);
  * the tight box of the ROI's current state: dotted line;
  * the outline of its current mask, when one exists: dotted line.
Annotated fullframes are regenerated from the catalogue and are never an authority.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ichthyoflow.schemas.catalogue import BoundingBox

Image.MAX_IMAGE_PIXELS = None

SCALE = 4
JPEG_QUALITY = 90
LINE_WIDTH = 1
TEXT_SIZE = 16
DASH, GAP = 6, 4  # dotted line pattern, in annotated pixels
CLASS_STYLE = {  # colour and label letter (same colours as the VAST renders)
    "tooth": ("lime", "T"),
    "denticle": ("cyan", "D"),
    "fragment": ("orange", "F"),
    "other": ("magenta", "O"),
}


@dataclass(frozen=True)
class AnnotatedRoi:
    number: int | None
    """ROI number; None for a draft (labelled DRAFT)."""
    roi_class: str
    tight: BoundingBox
    canonical: BoundingBox
    mask: np.ndarray | None = None
    """Current mask bitmap over `mask_box` (fullframe pixels), or None."""
    mask_box: BoundingBox | None = None


def render_annotated(src: str | os.PathLike, rois: list[AnnotatedRoi], dst: str | os.PathLike) -> tuple[int, int]:
    """Write the annotated JPEG for `src` with `rois`; returns its (width, height)."""
    with Image.open(src) as im:
        size = (im.width // SCALE, im.height // SCALE)
        base = im.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(base)
    font = ImageFont.load_default(size=TEXT_SIZE)
    for roi in sorted(rois, key=lambda r: (r.number is None, r.number or 0, r.tight.y1, r.tight.x1)):
        colour, letter = CLASS_STYLE[roi.roi_class]
        if roi.mask is not None and roi.mask_box is not None:
            _dotted_outline(base, roi.mask, roi.mask_box, colour)
        _dashed_rect(draw, _scaled(roi.tight), colour)
        canon = _scaled(roi.canonical)
        draw.rectangle(canon, outline=colour, width=LINE_WIDTH)
        label = f"DRAFT-{letter}" if roi.number is None else f"{roi.number:03}-{letter}"
        _, _, tw, th = draw.textbbox((0, 0), label, font=font)
        x, y = canon[0], canon[1] - th - LINE_WIDTH
        if y < 0:  # no room above the box: put the label just inside it
            y = canon[1] + LINE_WIDTH
        draw.text((x, y), label, fill=colour, font=font)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    base.save(tmp, "JPEG", quality=JPEG_QUALITY, subsampling=0)  # 4:4:4 keeps thin coloured lines crisp
    os.replace(tmp, dst)
    return size


def _scaled(box: BoundingBox) -> tuple[int, int, int, int]:
    """Box corners in annotated pixels (x2/y2 inclusive, as ImageDraw expects)."""
    return (box.x1 // SCALE, box.y1 // SCALE, max(box.x1 // SCALE, (box.x2 - 1) // SCALE),
            max(box.y1 // SCALE, (box.y2 - 1) // SCALE))


def _dashed_rect(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], colour: str) -> None:
    x1, y1, x2, y2 = box
    for (ax, ay), (bx, by) in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
        length = max(abs(bx - ax), abs(by - ay))
        if length == 0:
            continue
        for start in range(0, length, DASH + GAP):
            end = min(start + DASH, length)
            draw.line([(ax + (bx - ax) * start / length, ay + (by - ay) * start / length),
                       (ax + (bx - ax) * end / length, ay + (by - ay) * end / length)],
                      fill=colour, width=LINE_WIDTH)


def _dotted_outline(base: Image.Image, mask: np.ndarray, box: BoundingBox, colour: str) -> None:
    """Paint every other run of the mask's 1-px boundary, at annotated scale."""
    x1, y1 = box.x1 // SCALE, box.y1 // SCALE
    w = max(1, -(-box.x2 // SCALE) - x1)
    h = max(1, -(-box.y2 // SCALE) - y1)
    small = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize((w, h), Image.Resampling.NEAREST)) > 0
    padded = np.pad(small, 1)
    interior = padded[1:-1, 1:-1] & padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:]
    edge = small & ~interior
    ys, xs = np.nonzero(edge)
    keep = ((xs + ys) // (DASH // 2)) % 2 == 0
    rgb = Image.new("RGB", (1, 1), colour).getpixel((0, 0))
    pixels = base.load()
    for x, y in zip(xs[keep] + x1, ys[keep] + y1):
        if 0 <= x < base.width and 0 <= y < base.height:
            pixels[int(x), int(y)] = rgb
