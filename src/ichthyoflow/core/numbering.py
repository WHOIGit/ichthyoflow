"""ROI reading order and ROI-number assignment.

Spec (pipeline-data-contracts): "ROI numbers adopt historic AutoMorph object
numbers", "New ROI numbers follow sweep-line reading order", "ROI numbers are
never reused". `reading_order` is ported from `order_localizations` in
~/Projects/SIBERT/roi_numbering.py, using BoundingBox instead of x/y/h dicts.

Deciding *which* ROI corresponds to which AutoMorph object or existing object
(IoU, containment, chip placement, review) happens elsewhere; this module takes
those decisions as `adopted` and numbers everything else.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from ichthyoflow.schemas.catalogue import BoundingBox


def reading_order(boxes: Sequence[BoundingBox]) -> list[int]:
    """Return the indices of `boxes` in sweep-line reading order.

    Boxes are swept by top edge. A box whose top lies above the current row
    band's bottom edge joins the band and extends it downward; otherwise it
    starts a new band. Each band is read left to right. Ties keep input order.
    Zero-height boxes cannot occur: BoundingBox rejects them.
    """
    by_top = sorted(range(len(boxes)), key=lambda i: (boxes[i].y1, boxes[i].x1, i))

    order: list[int] = []
    band: list[int] = []
    band_bottom: int | None = None
    for i in by_top:
        box = boxes[i]
        # y2 is exclusive, so a box starting exactly at band_bottom only touches it
        if band_bottom is not None and box.y1 >= band_bottom:
            order.extend(sorted(band, key=lambda j: (boxes[j].x1, j)))
            band, band_bottom = [], None
        band.append(i)
        band_bottom = box.y2 if band_bottom is None else max(band_bottom, box.y2)
    order.extend(sorted(band, key=lambda j: (boxes[j].x1, j)))
    return order


@dataclass(frozen=True)
class NumberingHistory:
    """Everything a slide section has ever used, across all of its FFIDs.

    Include deleted and split ROIs: numbers are never reused.
    """

    roi_numbers: Iterable[int] = ()
    obj_numbers: Iterable[int] = ()
    automorph_series_lengths: Iterable[int] = ()

    def __post_init__(self) -> None:
        # freeze iterables (ranges, generators) so next_free() is repeatable
        for name in ("roi_numbers", "obj_numbers"):
            values = tuple(getattr(self, name))
            if any(v < 1 for v in values):
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, values)
        lengths = tuple(self.automorph_series_lengths)
        if any(v < 0 for v in lengths):
            raise ValueError("automorph_series_lengths must be >= 0")
        object.__setattr__(self, "automorph_series_lengths", lengths)

    def next_free(self) -> int:
        """One more than the highest ROI number, object number, or AutoMorph series length."""
        return 1 + max((*self.roi_numbers, *self.obj_numbers, *self.automorph_series_lengths), default=0)


def assign_roi_numbers(
    boxes: Sequence[BoundingBox],
    *,
    history: NumberingHistory,
    adopted: Mapping[int, int] | None = None,
    used_on_ffid: Collection[int] = (),
) -> list[int]:
    """Number a batch of ROIs of one FFID; returns numbers aligned with `boxes`.

    `adopted` maps a box index to a number it takes from a decided
    correspondence (an AutoMorph object, or an existing object on reimaging).
    Every other box gets a new number, consecutive from the slide section's
    next free number in reading order. `used_on_ffid` holds the numbers this
    FFID already has; an adopted number may not repeat one of them.
    """
    adopted = dict(adopted or {})
    for index, number in adopted.items():
        if not 0 <= index < len(boxes):
            raise IndexError(f"adopted index {index} names no box")
        if number < 1:
            raise ValueError(f"adopted number must be positive, got {number}")

    seen: set[int] = set()
    for number in adopted.values():
        if number in seen:
            raise ValueError(f"number {number} adopted by more than one ROI")
        if number in used_on_ffid:
            raise ValueError(f"number {number} is already used on this FFID")
        seen.add(number)

    next_number = history.next_free()
    too_high = [n for n in adopted.values() if n >= next_number]
    if too_high:
        # an adopted number must come from history (AutoMorph series, objects);
        # one at or past next_free means the history passed in is incomplete
        raise ValueError(f"adopted numbers {sorted(too_high)} are not in the slide section's history")

    numbers: list[int] = [0] * len(boxes)
    for index, number in adopted.items():
        numbers[index] = number
    new = [i for i in range(len(boxes)) if i not in adopted]
    for i in (new[k] for k in reading_order([boxes[j] for j in new])):
        numbers[i] = next_number
        next_number += 1
    return numbers
