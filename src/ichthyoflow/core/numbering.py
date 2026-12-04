"""ROI reading order, slide-section ROI-number assignment, and token-ROI reservation.

Spec (pipeline-data-contracts, task 1.3e):
- Imported ROI sets keep their numbers, gaps included.
- A slide section's next free number is one more than the highest ROI or object
  number ever assigned in it (including deleted ROIs and import tokens).
- A token ROI reserves an AutoMorph series via a ``created`` state followed at
  once by a ``deleted`` state with ``bbox=None``.
- New ROI batches are numbered consecutively in sweep-line reading order.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from ichthyoflow.core.ids import obj_id, roi_id
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    NumberingHistorySummary,
    ProcessingProvenance,
    ProducerKind,
    RoiClass,
    RoiStateRecord,
)


def reading_order(boxes: Sequence[BoundingBox]) -> list[int]:
    """Return the indices of ``boxes`` in sweep-line reading order.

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
    """Every ROI and object number a slide section has ever used, across all its FFIDs.

    Include deleted ROIs, split ROIs, and import tokens: numbers are never reused.
    """

    roi_numbers: Iterable[int] = ()
    obj_numbers: Iterable[int] = ()

    def __post_init__(self) -> None:
        # freeze iterables (ranges, generators) so next_free() is repeatable
        for name in ("roi_numbers", "obj_numbers"):
            values = tuple(getattr(self, name))
            if any(v < 1 for v in values):
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, values)

    @classmethod
    def from_summary(cls, summary: NumberingHistorySummary) -> "NumberingHistory":
        """Build a :class:`NumberingHistory` from the catalogue service summary."""
        return cls(roi_numbers=summary.roi_numbers, obj_numbers=summary.obj_numbers)

    def next_free(self) -> int:
        """One more than the highest ROI or object number ever assigned in the slide section."""
        return 1 + max((*self.roi_numbers, *self.obj_numbers), default=0)


def assign_roi_numbers(
    boxes: Sequence[BoundingBox],
    *,
    history: NumberingHistory,
    adopted: Mapping[int, int] | None = None,
    used_on_ffid: Collection[int] = (),
) -> list[int]:
    """Number a batch of ROIs of one FFID; returns numbers aligned with ``boxes``.

    ``adopted`` maps a box index to a number it takes from a decided
    correspondence (an existing object on reimaging). Every other box gets a
    new number, consecutive from the slide section's next free number in
    reading order. ``used_on_ffid`` holds the numbers this FFID already has;
    an adopted number may not repeat one of them.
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
        raise ValueError(f"adopted numbers {sorted(too_high)} are not in the slide section's history")

    numbers: list[int] = [0] * len(boxes)
    for index, number in adopted.items():
        numbers[index] = number
    new = [i for i in range(len(boxes)) if i not in adopted]
    for i in (new[k] for k in reading_order([boxes[j] for j in new])):
        numbers[i] = next_number
        next_number += 1
    return numbers


def build_token_roi_records(
    *,
    site: str,
    ssid: str,
    ffid: str,
    number: int,
    revision_prefix: str,
    producer_id: str,
    recorded_at: datetime,
    roi_class: RoiClass = RoiClass.OTHER,
    bbox: BoundingBox | None = None,
) -> tuple[RoiStateRecord, RoiStateRecord]:
    """Build the ``(created, deleted)`` record pair for a numbering-reservation token ROI.

    Writing both records through ``IchthyolithImprovClient.write_roi_states`` reserves
    ``number`` in the slide section's numbering history while excluding the token from
    ``current_roi_states`` and downstream materialization.
    """
    if number < 1:
        raise ValueError(f"token ROI number must be >= 1, got {number}")
    identity = CatalogueIdentity(
        site=site,
        ssid=ssid,
        ffid=ffid,
        roiid=roi_id(ffid, number),
        objid=obj_id(ssid, number),
    )
    created_rev = f"{revision_prefix}-token-{number:05d}-created"
    deleted_rev = f"{revision_prefix}-token-{number:05d}-deleted"
    created = RoiStateRecord(
        identity=identity,
        action=CatalogueAction.CREATED,
        roi_class=roi_class,
        bbox=bbox or BoundingBox(x1=0, y1=0, x2=1, y2=1),
        provenance=ProcessingProvenance(
            producer_kind=ProducerKind.HUMAN,
            producer_id=producer_id,
            revision_id=created_rev,
            recorded_at=recorded_at,
        ),
    )
    deleted = RoiStateRecord(
        identity=identity,
        action=CatalogueAction.DELETED,
        roi_class=roi_class,
        bbox=None,
        parent_roi_revision_id=created_rev,
        provenance=ProcessingProvenance(
            producer_kind=ProducerKind.HUMAN,
            producer_id=producer_id,
            revision_id=deleted_rev,
            parent_revision_id=created_rev,
            recorded_at=recorded_at,
        ),
    )
    return created, deleted
