"""ROI reading order and number assignment (spec: pipeline-data-contracts,
"ROI numbers adopt historic AutoMorph object numbers", "New ROI numbers follow
sweep-line reading order", "ROI numbers are never reused").

The first three tests are ported from ~/Projects/SIBERT/test_roi_numbering.py.
"""

import pytest

from ichthyoflow.core.numbering import NumberingHistory, assign_roi_numbers, reading_order
from ichthyoflow.schemas.catalogue import BoundingBox


def b(x1, y1, h, w=5):
    """Spec scenarios give boxes as (x1, y1, height); width does not matter."""
    return BoundingBox(x1=x1, y1=y1, x2=x1 + w, y2=y1 + h)


# --- reading order ------------------------------------------------------------

def test_row_bands_are_numbered_left_to_right_top_to_bottom():
    boxes = {"A": b(70, 0, 20), "B": b(10, 5, 10), "C": b(80, 50, 10), "D": b(20, 45, 10)}
    names = list(boxes)
    order = reading_order(list(boxes.values()))
    assert [names[i] for i in order] == ["B", "A", "D", "C"]


def test_vertically_chained_overlaps_share_one_row_band():
    # C does not overlap A, but B links them into one band
    boxes = [b(10, 0, 10), b(50, 8, 10), b(90, 16, 10), b(0, 26, 5)]
    assert reading_order(boxes) == [0, 1, 2, 3]


def test_touching_boxes_start_a_new_row_band():
    # A ends at row 10 (exclusive), B starts at row 10
    assert reading_order([b(90, 0, 10), b(0, 10, 10)]) == [0, 1]


def test_ties_keep_input_order():
    assert reading_order([b(5, 5, 5), b(5, 5, 5), b(5, 5, 5)]) == [0, 1, 2]


def test_input_is_not_reordered_in_place():
    boxes = [b(80, 50, 10), b(10, 5, 10)]
    reading_order(boxes)
    assert boxes == [b(80, 50, 10), b(10, 5, 10)]


def test_zero_height_box_cannot_exist():
    # the spec's "zero-height boxes SHALL be rejected" is enforced by BoundingBox
    with pytest.raises(ValueError):
        BoundingBox(x1=0, y1=5, x2=10, y2=5)


# --- next free number -----------------------------------------------------------

def test_new_slide_section_starts_at_one():
    assert NumberingHistory().next_free() == 1


def test_new_roi_is_numbered_after_the_automorph_series():
    assert NumberingHistory(automorph_series_lengths=(1178,)).next_free() == 1179


def test_numbers_are_unique_across_a_slide_sections_ffids():
    # Z200 has ROIs up to 1240, Z100 has an AutoMorph series of 900
    history = NumberingHistory(roi_numbers=range(1, 1241), automorph_series_lengths=(900,))
    assert history.next_free() == 1241


def test_object_numbers_count_too():
    assert NumberingHistory(roi_numbers=(1, 2), obj_numbers=(7,)).next_free() == 8


def test_history_rejects_non_positive_numbers():
    with pytest.raises(ValueError):
        NumberingHistory(roi_numbers=(0,))
    with pytest.raises(ValueError):
        NumberingHistory(automorph_series_lengths=(-1,))


# --- assignment -----------------------------------------------------------------

def test_no_history_numbers_from_one_in_reading_order():
    boxes = [b(70, 0, 20), b(10, 5, 10), b(80, 50, 10), b(20, 45, 10)]  # A B C D
    assert assign_roi_numbers(boxes, history=NumberingHistory()) == [2, 1, 4, 3]


def test_later_rois_continue_after_the_highest_assigned_number():
    # ROIs 1..12 were assigned, 12 was deleted (still in history), review adds two
    history = NumberingHistory(roi_numbers=range(1, 13))
    added = [b(50, 100, 10), b(10, 100, 10)]
    assert assign_roi_numbers(added, history=history) == [14, 13]


def test_gsheet_coded_automorph_object_keeps_its_number():
    history = NumberingHistory(automorph_series_lengths=(1178,))
    boxes = [b(10, 10, 10), b(500, 500, 10), b(10, 900, 10)]
    numbers = assign_roi_numbers(boxes, history=history, adopted={1: 290})
    assert numbers == [1179, 290, 1180]


def test_adopted_numbers_must_be_unique_in_the_batch():
    with pytest.raises(ValueError, match="290"):
        assign_roi_numbers(
            [b(0, 0, 5), b(9, 0, 5)], history=NumberingHistory(automorph_series_lengths=(300,)), adopted={0: 290, 1: 290}
        )


def test_adopted_number_already_used_on_the_ffid_is_rejected():
    history = NumberingHistory(roi_numbers=(290,))
    with pytest.raises(ValueError, match="290"):
        assign_roi_numbers([b(0, 0, 5)], history=history, adopted={0: 290}, used_on_ffid={290})


def test_adopted_index_must_name_a_box():
    with pytest.raises(IndexError):
        assign_roi_numbers([b(0, 0, 5)], history=NumberingHistory(automorph_series_lengths=(300,)), adopted={3: 290})


def test_adopted_number_must_be_positive():
    with pytest.raises(ValueError):
        assign_roi_numbers([b(0, 0, 5)], history=NumberingHistory(), adopted={0: 0})


def test_empty_batch_assigns_nothing():
    assert assign_roi_numbers([], history=NumberingHistory(roi_numbers=(4,))) == []


def test_adopted_number_outside_history_is_rejected():
    # 290 would collide with the fresh numbers if the AutoMorph series were missing
    with pytest.raises(ValueError, match="history"):
        assign_roi_numbers([b(0, 0, 5)], history=NumberingHistory(), adopted={0: 290})
