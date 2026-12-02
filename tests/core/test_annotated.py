"""fullframe_annotated drawing rules: canonical cut solid, tight box dotted, mask outline dotted."""

import numpy as np
from PIL import Image

from ichthyoflow.core.annotated import AnnotatedRoi, render_annotated
from ichthyoflow.schemas.catalogue import BoundingBox

LIME = np.array([0, 255, 0])


def _is_lime(px):
    return abs(int(px[0]) - 0) < 60 and int(px[1]) > 190 and int(px[2]) < 60


def _render(tmp_path, rois, size=(800, 600)):
    Image.new("RGB", size, (40, 40, 40)).save(tmp_path / "ff.png")
    out = tmp_path / "a.jpg"
    return render_annotated(tmp_path / "ff.png", rois, out), np.asarray(Image.open(out).convert("RGB"))


def test_quarter_size_jpeg(tmp_path):
    (w, h), arr = _render(tmp_path, [], size=(803, 601))
    assert (w, h) == (200, 150) and arr.shape == (150, 200, 3)
    assert Image.open(tmp_path / "a.jpg").format == "JPEG"


def test_canonical_cut_is_solid_and_tight_box_is_dotted(tmp_path):
    roi = AnnotatedRoi(number=7, roi_class="tooth", tight=BoundingBox(x1=200, y1=200, x2=600, y2=440),
                       canonical=BoundingBox(x1=120, y1=120, x2=680, y2=520))
    _, arr = _render(tmp_path, [roi])
    canon_top = [_is_lime(arr[30, x]) for x in range(40, 160)]   # y = 120/4
    tight_top = [_is_lime(arr[50, x]) for x in range(60, 140)]   # y = 200/4
    assert all(canon_top)                       # solid
    assert any(tight_top) and not all(tight_top)  # dotted: drawn with gaps


def test_mask_outline_is_drawn_dotted_inside_the_tight_box(tmp_path):
    mask = np.zeros((240, 400), dtype=bool)
    mask[40:200, 80:320] = True
    roi = AnnotatedRoi(number=1, roi_class="tooth", tight=BoundingBox(x1=200, y1=200, x2=600, y2=440),
                       canonical=BoundingBox(x1=120, y1=120, x2=680, y2=520),
                       mask=mask, mask_box=BoundingBox(x1=200, y1=200, x2=600, y2=440))
    _, arr = _render(tmp_path, [roi])
    edge_row = [_is_lime(arr[60, x]) for x in range(75, 125)]  # mask top edge at y=(200+40)/4
    assert any(edge_row) and not all(edge_row)
    assert not _is_lime(arr[80, 100])  # mask interior is not filled


def test_draft_is_drawn_in_class_colour_without_a_number(tmp_path):
    draft = AnnotatedRoi(number=None, roi_class="tooth", tight=BoundingBox(x1=200, y1=200, x2=600, y2=440),
                         canonical=BoundingBox(x1=120, y1=120, x2=680, y2=520))
    _, arr = _render(tmp_path, [draft])
    assert all(_is_lime(arr[30, x]) for x in range(40, 160))      # canonical cut, solid, class colour
    label_band = arr[10:28, 30:110]                               # "DRAFT-T" above the cut
    assert sum(_is_lime(px) for row in label_band for px in row) > 20
