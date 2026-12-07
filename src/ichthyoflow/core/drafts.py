"""Draft ROI lifecycle: detection matching, retirement, batch validation, and mask carry-over.

Implements ``define-pipeline-data-contracts`` task 1.3d:
- New detected boxes become drafts (``{ffid}__draft_{roi_coords}``).
- Re-detection on an FFID with numbered ROIs appends inference states to
  strict one-to-one ``IoU >= 0.5`` matches, retires superseded unreviewed drafts
  (``action=retired``), and drafts every unmatched or ambiguous box.
- Validating an FFID's drafts (via review import or force-validation) numbers all
  validated boxes as one batch in reading order, retires/deletes the draft ids,
  and carries over any draft's current mask state to ``(new_roiid, new_objid)``
  with the same ``mask_sha256`` and no new ``mask_geometry`` row.
- Morphotype inference skips drafts and reports them as waiting for validation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from ichthyolith_db.client import IchthyolithImprovClient
from ichthyolith_db.index import RoiStateIndex

from ichthyoflow.core.ids import draft_id, obj_id, roi_id
from ichthyoflow.core.numbering import NumberingHistory, assign_roi_numbers
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
    MaskStateRecord,
    ProcessingProvenance,
    ProducerKind,
    RoiClass,
    RoiStateRecord,
    RoiStateRef,
)
from ichthyoflow.schemas.ingestion import DetectedRoi

_INACTIVE_ACTIONS = frozenset({CatalogueAction.DELETED.value, CatalogueAction.RETIRED.value})
_MORPHOTYPE_CLASSES = frozenset({RoiClass.TOOTH.value, RoiClass.DENTICLE.value})


def bbox_iou(a: BoundingBox, b: BoundingBox) -> float:
    """Intersection-over-union of two axis-aligned pixel boxes."""
    ix1 = max(a.x1, b.x1)
    iy1 = max(a.y1, b.y1)
    ix2 = min(a.x2, b.x2)
    iy2 = min(a.y2, b.y2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = a.width * a.height
    area_b = b.width * b.height
    return inter / (area_a + area_b - inter)


@dataclass(frozen=True)
class DetectionPlan:
    """Catalogue writes produced by one detection pass on an FFID."""

    matched_roi_writes: list[RoiStateRecord]
    new_draft_writes: list[RoiStateRecord]
    retired_draft_writes: list[RoiStateRecord]

    def all_records(self) -> list[RoiStateRecord]:
        return [*self.matched_roi_writes, *self.new_draft_writes, *self.retired_draft_writes]


def plan_detection_writes(
    *,
    ffid: str,
    site: str,
    ssid: str,
    detections: Sequence[DetectedRoi],
    current_states: Mapping[str, RoiStateIndex],
    inference_provenance: Callable[[str, int], ProcessingProvenance],
    system_provenance: Callable[[str, str], ProcessingProvenance],
    options: Mapping[str, object] | None = None,
    iou_threshold: float = 0.5,
) -> DetectionPlan:
    """Plan append-only ``roi_state`` writes for a detection run on ``ffid``.

    Parameters
    ----------
    inference_provenance:
        ``(entity_id, det_index) -> ProcessingProvenance`` with ``producer_kind=INFERENCE``.
    system_provenance:
        ``(draft_id, parent_revision_id) -> ProcessingProvenance`` with ``producer_kind=SYSTEM``
        used when retiring superseded unreviewed drafts.
    """
    active_numbered: dict[str, tuple[RoiStateIndex, BoundingBox]] = {}
    active_drafts: dict[str, RoiStateIndex] = {}
    for ent_id, row in current_states.items():
        if row.action in _INACTIVE_ACTIONS:
            continue
        if row.roiid is not None:
            if row.x1 is None or row.y1 is None or row.x2 is None or row.y2 is None:
                continue
            active_numbered[row.roiid] = (
                row,
                BoundingBox(x1=row.x1, y1=row.y1, x2=row.x2, y2=row.y2),
            )
        else:
            active_drafts[ent_id] = row

    det_to_rois: dict[int, list[str]] = defaultdict(list)
    roi_to_dets: dict[str, list[int]] = defaultdict(list)
    for idx, det in enumerate(detections):
        for r_id, (_, r_box) in active_numbered.items():
            if bbox_iou(det.bbox, r_box) >= iou_threshold:
                det_to_rois[idx].append(r_id)
                roi_to_dets[r_id].append(idx)

    matched_roi_writes: list[RoiStateRecord] = []
    draft_by_id: dict[str, tuple[int, DetectedRoi]] = {}
    opt_dict = dict(options) if options is not None else None

    for idx, det in enumerate(detections):
        rois = det_to_rois.get(idx, [])
        if len(rois) == 1 and len(roi_to_dets[rois[0]]) == 1:
            r_id = rois[0]
            row, _ = active_numbered[r_id]
            assert row.objid is not None
            ident = CatalogueIdentity(
                site=site, ssid=ssid, ffid=ffid, roiid=r_id, objid=row.objid
            )
            matched_roi_writes.append(
                RoiStateRecord(
                    identity=ident,
                    action=CatalogueAction.INFERRED,
                    roi_class=det.roi_class,
                    bbox=det.bbox,
                    confidence=det.confidence,
                    options=opt_dict,
                    provenance=inference_provenance(r_id, idx),
                )
            )
        else:
            d_id = draft_id(ffid, det.bbox)
            prior = draft_by_id.get(d_id)
            if prior is None or det.confidence > prior[1].confidence:
                draft_by_id[d_id] = (idx, det)

    new_draft_writes: list[RoiStateRecord] = []
    for d_id, (idx, det) in draft_by_id.items():
        ident = DraftIdentity(site=site, ssid=ssid, ffid=ffid, draft_id=d_id)
        new_draft_writes.append(
            RoiStateRecord(
                identity=ident,
                action=CatalogueAction.INFERRED,
                roi_class=det.roi_class,
                bbox=det.bbox,
                confidence=det.confidence,
                options=opt_dict,
                provenance=inference_provenance(d_id, idx),
            )
        )

    retired_draft_writes: list[RoiStateRecord] = []
    for d_id, row in active_drafts.items():
        if d_id in draft_by_id:
            continue
        ident = DraftIdentity(site=site, ssid=ssid, ffid=ffid, draft_id=d_id)
        retired_draft_writes.append(
            RoiStateRecord(
                identity=ident,
                action=CatalogueAction.RETIRED,
                roi_class=RoiClass(row.roi_class),
                bbox=None,
                parent_roi_revision_id=row.revision_id,
                provenance=system_provenance(d_id, row.revision_id),
            )
        )

    return DetectionPlan(
        matched_roi_writes=matched_roi_writes,
        new_draft_writes=new_draft_writes,
        retired_draft_writes=retired_draft_writes,
    )


@dataclass(frozen=True)
class DraftValidationPlan:
    """Durable, replay-safe plan for draft validation, numbering, retirement, and mask carry-over."""

    roi_records: list[RoiStateRecord]
    numbered_sources: list[tuple[RoiStateRecord, str | None]]
    revision_prefix: str
    recorded_at: datetime

    def to_detail(self) -> dict[str, object]:
        return {
            "roi_records": [r.model_dump(mode="json") for r in self.roi_records],
            "numbered_sources": [
                {
                    "record": rec.model_dump(mode="json"),
                    "src_draft": src_draft,
                }
                for rec, src_draft in self.numbered_sources
            ],
            "revision_prefix": self.revision_prefix,
            "recorded_at": self.recorded_at.isoformat(),
        }

    @classmethod
    def from_detail(cls, data: Mapping[str, object]) -> "DraftValidationPlan":
        roi_records = [RoiStateRecord.model_validate(item) for item in data["roi_records"]]  # type: ignore[union-attr]
        numbered_sources = [
            (
                RoiStateRecord.model_validate(entry["record"]),
                entry["src_draft"],
            )
            for entry in data["numbered_sources"]  # type: ignore[union-attr]
        ]
        return cls(
            roi_records=roi_records,
            numbered_sources=numbered_sources,
            revision_prefix=str(data["revision_prefix"]),
            recorded_at=datetime.fromisoformat(str(data["recorded_at"])),
        )


def plan_draft_validation(
    client: IchthyolithImprovClient,
    ffid: str,
    *,
    reviewer_id: str,
    recorded_at: datetime,
    revision_prefix: str,
    accepted_draft_ids: Sequence[str] | None = None,
    corrected_drafts: Mapping[str, tuple[BoundingBox, RoiClass]] | None = None,
    added_boxes: Sequence[tuple[BoundingBox, RoiClass]] = (),
    rejected_draft_ids: Sequence[str] | None = None,
    force_validate_all: bool = False,
) -> DraftValidationPlan:
    """Build a deterministic, serializable validation/numbering plan without writing to the catalogue."""
    ff = client.get_fullframe(ffid)
    if ff is None:
        raise ValueError(f"fullframe {ffid!r} is not registered")

    current = client.current_roi_states(ffid)
    active_drafts = {
        ent_id: row
        for ent_id, row in current.items()
        if row.roiid is None and row.action not in _INACTIVE_ACTIONS
    }

    corrected = dict(corrected_drafts or {})
    rejected = set(rejected_draft_ids or ())
    if force_validate_all:
        accepted = [d for d in sorted(active_drafts) if d not in corrected and d not in rejected]
    else:
        accepted = list(accepted_draft_ids or ())

    # Sanity-check disjoint decisions over known active drafts.
    seen_drafts: set[str] = set()
    for group_name, ids in (
        ("accepted", accepted),
        ("corrected", list(corrected)),
        ("rejected", list(rejected)),
    ):
        for d_id in ids:
            if d_id not in active_drafts:
                raise ValueError(f"{group_name} draft {d_id!r} is not an active draft on {ffid!r}")
            if d_id in seen_drafts:
                raise ValueError(f"draft {d_id!r} appears in more than one decision set")
            seen_drafts.add(d_id)

    # Collect items to number as one batch.
    # Each entry: (box, roi_class, action, source_draft_id_or_None, parent_rev_or_None)
    to_number: list[tuple[BoundingBox, RoiClass, CatalogueAction, str | None, str | None]] = []
    for d_id in accepted:
        row = active_drafts[d_id]
        assert row.x1 is not None and row.y1 is not None and row.x2 is not None and row.y2 is not None
        box = BoundingBox(x1=row.x1, y1=row.y1, x2=row.x2, y2=row.y2)
        to_number.append((box, RoiClass(row.roi_class), CatalogueAction.ACCEPTED, d_id, row.revision_id))
    for d_id, (new_box, new_class) in corrected.items():
        row = active_drafts[d_id]
        to_number.append((new_box, new_class, CatalogueAction.CORRECTED, d_id, row.revision_id))
    for new_box, new_class in added_boxes:
        to_number.append((new_box, new_class, CatalogueAction.CREATED, None, None))

    history = NumberingHistory.from_summary(client.numbering_history(ff.ssid))
    numbers = (
        assign_roi_numbers([item[0] for item in to_number], history=history)
        if to_number
        else []
    )

    roi_records: list[RoiStateRecord] = []
    numbered_meta: list[tuple[RoiStateRecord, str | None]] = []

    for num, (box, roi_class, action, src_draft, parent_rev) in zip(numbers, to_number):
        new_roiid = roi_id(ffid, num)
        new_objid = obj_id(ff.ssid, num)
        rev_id = f"{revision_prefix}-roi{num:05d}"
        ident = CatalogueIdentity(
            site=ff.site, ssid=ff.ssid, ffid=ffid, roiid=new_roiid, objid=new_objid
        )
        rec = RoiStateRecord(
            identity=ident,
            action=action,
            roi_class=roi_class,
            bbox=box,
            parent_roi_revision_id=parent_rev,
            provenance=ProcessingProvenance(
                producer_kind=ProducerKind.HUMAN,
                producer_id=reviewer_id,
                revision_id=rev_id,
                parent_revision_id=parent_rev,
                batch_id=revision_prefix,
                recorded_at=recorded_at,
            ),
        )
        roi_records.append(rec)
        numbered_meta.append((rec, src_draft))

    # Retire validated drafts and delete rejected drafts.
    for idx, d_id in enumerate([*accepted, *corrected.keys()]):
        row = active_drafts[d_id]
        rev_id = f"{revision_prefix}-retire-{idx:05d}"
        roi_records.append(
            RoiStateRecord(
                identity=DraftIdentity(site=ff.site, ssid=ff.ssid, ffid=ffid, draft_id=d_id),
                action=CatalogueAction.RETIRED,
                roi_class=RoiClass(row.roi_class),
                bbox=None,
                parent_roi_revision_id=row.revision_id,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN,
                    producer_id=reviewer_id,
                    revision_id=rev_id,
                    parent_revision_id=row.revision_id,
                    batch_id=revision_prefix,
                    recorded_at=recorded_at,
                ),
            )
        )

    for idx, d_id in enumerate(sorted(rejected)):
        row = active_drafts[d_id]
        rev_id = f"{revision_prefix}-delete-{idx:05d}"
        roi_records.append(
            RoiStateRecord(
                identity=DraftIdentity(site=ff.site, ssid=ff.ssid, ffid=ffid, draft_id=d_id),
                action=CatalogueAction.DELETED,
                roi_class=RoiClass(row.roi_class),
                bbox=None,
                parent_roi_revision_id=row.revision_id,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN,
                    producer_id=reviewer_id,
                    revision_id=rev_id,
                    parent_revision_id=row.revision_id,
                    batch_id=revision_prefix,
                    recorded_at=recorded_at,
                ),
            )
        )

    return DraftValidationPlan(
        roi_records=roi_records,
        numbered_sources=numbered_meta,
        revision_prefix=revision_prefix,
        recorded_at=recorded_at,
    )


def execute_draft_validation_plan(
    client: IchthyolithImprovClient,
    plan: DraftValidationPlan,
) -> list[RoiStateRef]:
    """Commit a :class:`DraftValidationPlan` idempotently (ROI states, then mask carry-over)."""
    allocated_by_rev: dict[str, int] = {}
    if plan.roi_records:
        allocated = client.write_roi_states(plan.roi_records)
        allocated_by_rev = {a.revision_id: int(a.mark or 0) for a in allocated}

    refs: list[RoiStateRef] = []
    mask_carry_records: list[MaskStateRecord] = []

    for rec, src_draft in plan.numbered_sources:
        assert isinstance(rec.identity, CatalogueIdentity)
        assert rec.roi_revision_id is not None and rec.bbox is not None
        mark = allocated_by_rev[rec.roi_revision_id]
        ref = RoiStateRef(
            identity=rec.identity,
            roi_revision_id=rec.roi_revision_id,
            roi_mark=mark,
            bbox=rec.bbox,
        )
        refs.append(ref)

        if src_draft is not None:
            draft_masks = client.current_mask_states(src_draft)
            for m_idx, mrow in enumerate(draft_masks):
                mask_rev_id = f"{plan.revision_prefix}-mask-{rec.identity.roiid.rsplit('__roi', 1)[1]}-{m_idx}"
                mask_carry_records.append(
                    MaskStateRecord(
                        roi=ref,
                        objid=rec.identity.objid,
                        mask_sha256=mrow.mask_sha256,
                        review_status=mrow.review_status,  # type: ignore[arg-type]
                        parent_mask_revision_id=mrow.revision_id,
                        provenance=ProcessingProvenance(
                            producer_kind=ProducerKind.SYSTEM,
                            producer_id="ichthyoflow-draft-validation",
                            revision_id=mask_rev_id,
                            parent_revision_id=mrow.revision_id,
                            recorded_at=plan.recorded_at,
                        ),
                    )
                )

    if mask_carry_records:
        client.write_mask_states(mask_carry_records)

    return refs


def validate_and_number_drafts(
    client: IchthyolithImprovClient,
    ffid: str,
    *,
    reviewer_id: str,
    recorded_at: datetime,
    revision_prefix: str,
    accepted_draft_ids: Sequence[str] | None = None,
    corrected_drafts: Mapping[str, tuple[BoundingBox, RoiClass]] | None = None,
    added_boxes: Sequence[tuple[BoundingBox, RoiClass]] = (),
    rejected_draft_ids: Sequence[str] | None = None,
    force_validate_all: bool = False,
) -> list[RoiStateRef]:
    """Validate and number an FFID's drafts as one reading-order batch.

    - Assigns consecutive ROI numbers from ``client.numbering_history(ssid).next_free()``.
    - Appends human ``roi_state`` records under the new ``roiid``s (with draft revisions as parents).
    - Retires every validated draft id (``action=retired``, ``bbox=None``) and deletes every
      rejected draft id (``action=deleted``, ``bbox=None``).
    - Re-appends any validated draft's current mask state under ``(new_roiid, new_objid)``
      with the same ``mask_sha256`` without writing any new ``mask_geometry`` row.
    """
    plan = plan_draft_validation(
        client,
        ffid,
        reviewer_id=reviewer_id,
        recorded_at=recorded_at,
        revision_prefix=revision_prefix,
        accepted_draft_ids=accepted_draft_ids,
        corrected_drafts=corrected_drafts,
        added_boxes=added_boxes,
        rejected_draft_ids=rejected_draft_ids,
        force_validate_all=force_validate_all,
    )
    return execute_draft_validation_plan(client, plan)


def select_morphotype_eligible(
    current_states: Mapping[str, RoiStateIndex],
    *,
    allowed_classes: frozenset[str] = _MORPHOTYPE_CLASSES,
) -> tuple[list[RoiStateIndex], list[RoiStateIndex]]:
    """Partition an FFID's current ROI states into ``(eligible_numbered, waiting_drafts)``.

    Drafts are never eligible for morphotype classification until validated and numbered.
    """
    numbered: list[RoiStateIndex] = []
    waiting_drafts: list[RoiStateIndex] = []
    for row in current_states.values():
        if row.action in _INACTIVE_ACTIONS:
            continue
        if row.roiid is None:
            waiting_drafts.append(row)
        elif row.roi_class in allowed_classes:
            numbered.append(row)
    numbered.sort(key=lambda r: r.entity_id)
    waiting_drafts.sort(key=lambda r: r.entity_id)
    return numbered, waiting_drafts
