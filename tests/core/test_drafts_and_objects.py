"""Draft ROI lifecycle (task 1.3d) and object resolution (task 1.4) against ichthyolith-db."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ichthyoflow.core.drafts import (
    bbox_iou,
    plan_detection_writes,
    select_morphotype_eligible,
    validate_and_number_drafts,
)
from ichthyoflow.core.ids import draft_id
from ichthyoflow.core.masks import from_bitmap
from ichthyoflow.core.objects import (
    default_objid,
    resolve_canonical_roi,
    resolve_object_rois,
    resolve_roi_objects,
)
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CanonicalPublication,
    CatalogueAction,
    CatalogueIdentity,
    FullframeRegistration,
    MarginMode,
    MaskStateRecord,
    ModelRef,
    ModelRegistration,
    ModelTask,
    ObjectLinkCreate,
    ObjectLinkKind,
    ProcessingProvenance,
    ProducerKind,
    PublishedFile,
    ResolvedMargin,
    RoiClass,
    RoiStateRecord,
    RoiStateRef,
)
from ichthyoflow.schemas.ingestion import DetectedRoi
from ichthyoflow.stores.catalogue import CatalogueClientError, put_geometry

SITE = "TN449-3GC"
SAMPLE = "104-106cm"
SSID = f"{SITE}__{SAMPLE}__N1of1"
FFID_Z200 = f"{SSID}_Z200"
FFID_Z100 = f"{SSID}_Z100"
T0 = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
MODEL = ModelRef(name="yolo26s.pt", sha256="1" * 64)


def _register_ff(client, ffid: str, zoom: str, offset_min: int = 0) -> None:
    if client.get_model(MODEL.sha256) is None:
        client.register_model(
            ModelRegistration(
                name=MODEL.name,
                sha256=MODEL.sha256,
                size_bytes=1024,
                s3_key=f"models/{MODEL.name}",
                task=ModelTask.DETECTOR,
                framework="sati",
            )
        )
    client.register_fullframe(
        FullframeRegistration(
            site=SITE,
            sample=SAMPLE,
            nof="N1of1",
            internal_id=None,
            ffid=ffid,
            zoom=zoom,
            instrument_id="whoi_keyence",
            acquired_at=T0 + timedelta(minutes=offset_min),
            width=2000,
            height=2000,
            ff_key=f"fullframe_fullres/{SITE}/{ffid}.png",
        )
    )


def _inf_prov(prefix: str, minutes: int = 0):
    def make(ent: str, idx: int) -> ProcessingProvenance:
        return ProcessingProvenance(
            producer_kind=ProducerKind.INFERENCE,
            producer_id="sati",
            revision_id=f"{prefix}-{idx}",
            recorded_at=T0 + timedelta(minutes=minutes),
            model_ref=MODEL,
        )

    return make


def _sys_prov(prefix: str, minutes: int = 0):
    counter = {"n": 0}

    def make(d_id: str, parent_rev: str) -> ProcessingProvenance:
        counter["n"] += 1
        return ProcessingProvenance(
            producer_kind=ProducerKind.SYSTEM,
            producer_id="ichthyoflow",
            revision_id=f"{prefix}-sys-{counter['n']}",
            parent_revision_id=parent_rev,
            recorded_at=T0 + timedelta(minutes=minutes),
        )

    return make


# --- Task 1.3d: drafts lifecycle ----------------------------------------------


def test_detection_drafts_supersession_and_human_rejection_persistence(catalogue_client):
    _register_ff(catalogue_client, FFID_Z200, "Z200")
    boxes = [
        BoundingBox(x1=100, y1=100, x2=180, y2=180),
        BoundingBox(x1=300, y1=100, x2=380, y2=180),
        BoundingBox(x1=500, y1=100, x2=580, y2=180),
    ]
    dets1 = [DetectedRoi(bbox=b, roi_class=RoiClass.TOOTH, confidence=0.9) for b in boxes]
    plan1 = plan_detection_writes(
        ffid=FFID_Z200,
        site=SITE,
        ssid=SSID,
        detections=dets1,
        current_states=catalogue_client.current_roi_states(FFID_Z200),
        inference_provenance=_inf_prov("det1", 0),
        system_provenance=_sys_prov("det1", 0),
    )
    assert len(plan1.new_draft_writes) == 3
    assert plan1.matched_roi_writes == [] and plan1.retired_draft_writes == []
    catalogue_client.write_roi_states(plan1.all_records())
    assert catalogue_client.numbering_history(SSID).roi_numbers == []

    # Second detection drops box[2] and adds a new box[3]: box[2] draft is retired.
    box3 = BoundingBox(x1=700, y1=100, x2=780, y2=180)
    dets2 = [
        DetectedRoi(bbox=boxes[0], roi_class=RoiClass.TOOTH, confidence=0.95),
        DetectedRoi(bbox=boxes[1], roi_class=RoiClass.DENTICLE, confidence=0.85),
        DetectedRoi(bbox=box3, roi_class=RoiClass.TOOTH, confidence=0.88),
    ]
    plan2 = plan_detection_writes(
        ffid=FFID_Z200,
        site=SITE,
        ssid=SSID,
        detections=dets2,
        current_states=catalogue_client.current_roi_states(FFID_Z200),
        inference_provenance=_inf_prov("det2", 5),
        system_provenance=_sys_prov("det2", 5),
    )
    assert len(plan2.retired_draft_writes) == 1
    assert plan2.retired_draft_writes[0].identity.entity_id == draft_id(FFID_Z200, boxes[2])
    catalogue_client.write_roi_states(plan2.all_records())
    cur = catalogue_client.current_roi_states(FFID_Z200)
    assert set(cur) == {draft_id(FFID_Z200, boxes[0]), draft_id(FFID_Z200, boxes[1]), draft_id(FFID_Z200, box3)}

    # Reject boxes[1], keep boxes[0] and box3; re-detecting boxes[1] stays excluded!
    validate_and_number_drafts(
        catalogue_client,
        FFID_Z200,
        reviewer_id="alice",
        recorded_at=T0 + timedelta(minutes=10),
        revision_prefix="rev-v1",
        accepted_draft_ids=[draft_id(FFID_Z200, boxes[0]), draft_id(FFID_Z200, box3)],
        rejected_draft_ids=[draft_id(FFID_Z200, boxes[1])],
    )
    # Re-detecting the rejected draft box must not resurrect it in current_roi_states.
    plan3 = plan_detection_writes(
        ffid=FFID_Z200,
        site=SITE,
        ssid=SSID,
        detections=[DetectedRoi(bbox=boxes[1], roi_class=RoiClass.DENTICLE, confidence=0.99)],
        current_states=catalogue_client.current_roi_states(FFID_Z200),
        inference_provenance=_inf_prov("det3", 15),
        system_provenance=_sys_prov("det3", 15),
    )
    catalogue_client.write_roi_states(plan3.all_records())
    assert draft_id(FFID_Z200, boxes[1]) not in catalogue_client.current_roi_states(FFID_Z200)


def test_redetection_matches_unique_roi_and_drafts_ambiguous_box(catalogue_client):
    _register_ff(catalogue_client, FFID_Z200, "Z200")
    b1 = BoundingBox(x1=100, y1=100, x2=200, y2=200)
    b2 = BoundingBox(x1=110, y1=100, x2=210, y2=200)  # overlaps b1 heavily
    b3 = BoundingBox(x1=500, y1=100, x2=600, y2=200)
    # Seed 3 numbered ROIs
    recs = [
        RoiStateRecord(
            identity=CatalogueIdentity(
                site=SITE, ssid=SSID, ffid=FFID_Z200,
                roiid=f"{FFID_Z200}__roi{n:05d}", objid=f"{SSID}__obj{n:05d}",
            ),
            action=CatalogueAction.CREATED,
            roi_class=RoiClass.TOOTH,
            bbox=bx,
            provenance=ProcessingProvenance(
                producer_kind=ProducerKind.HUMAN, producer_id="alice",
                revision_id=f"seed-{n}", recorded_at=T0,
            ),
        )
        for n, bx in ((1, b1), (2, b2), (3, b3))
    ]
    catalogue_client.write_roi_states(recs)

    # Box matching both ROI 1 and ROI 2 at IoU >= 0.5 -> MUST become a draft!
    ambiguous = BoundingBox(x1=105, y1=100, x2=205, y2=200)
    assert bbox_iou(ambiguous, b1) >= 0.5 and bbox_iou(ambiguous, b2) >= 0.5
    # Box matching only ROI 3 -> appended as inference state on ROI 3
    clean = BoundingBox(x1=502, y1=100, x2=602, y2=200)
    plan = plan_detection_writes(
        ffid=FFID_Z200,
        site=SITE,
        ssid=SSID,
        detections=[
            DetectedRoi(bbox=ambiguous, roi_class=RoiClass.TOOTH, confidence=0.8),
            DetectedRoi(bbox=clean, roi_class=RoiClass.TOOTH, confidence=0.9),
        ],
        current_states=catalogue_client.current_roi_states(FFID_Z200),
        inference_provenance=_inf_prov("redet", 5),
        system_provenance=_sys_prov("redet", 5),
    )
    assert [r.identity.entity_id for r in plan.matched_roi_writes] == [f"{FFID_Z200}__roi00003"]
    assert [r.identity.entity_id for r in plan.new_draft_writes] == [draft_id(FFID_Z200, ambiguous)]


def test_draft_validation_carries_mask_without_new_geometry_and_morphotype_skips_drafts(catalogue_client):
    _register_ff(catalogue_client, FFID_Z200, "Z200")
    box_a = BoundingBox(x1=300, y1=10, x2=360, y2=70)
    box_b = BoundingBox(x1=50, y1=10, x2=110, y2=70)  # earlier in reading order!
    plan = plan_detection_writes(
        ffid=FFID_Z200,
        site=SITE,
        ssid=SSID,
        detections=[
            DetectedRoi(bbox=box_a, roi_class=RoiClass.TOOTH, confidence=0.9),
            DetectedRoi(bbox=box_b, roi_class=RoiClass.DENTICLE, confidence=0.85),
        ],
        current_states={},
        inference_provenance=_inf_prov("det", 0),
        system_provenance=_sys_prov("det", 0),
    )
    allocated = catalogue_client.write_roi_states(plan.all_records())
    rev_by_ent = {a.entity_id: (a.revision_id, a.mark) for a in allocated}

    # Morphotype skips both drafts
    eligible, waiting = select_morphotype_eligible(catalogue_client.current_roi_states(FFID_Z200))
    assert eligible == [] and len(waiting) == 2

    # Attach an inferred mask to draft box_b
    d_b = draft_id(FFID_Z200, box_b)
    bmp = np.zeros((20, 20), dtype=bool)
    bmp[0:20, 0:20] = True
    geom = from_bitmap(FFID_Z200, bmp, origin=(60, 20))
    assert put_geometry(catalogue_client, geom, site=SITE, ssid=SSID) is True
    d_rev, d_mark = rev_by_ent[d_b]
    catalogue_client.write_mask_state(
        MaskStateRecord(
            roi=RoiStateRef(
                identity=plan.new_draft_writes[1].identity,
                roi_revision_id=d_rev,
                roi_mark=d_mark,
                bbox=box_b,
            ),
            objid=None,
            mask_sha256=geom.mask_sha256,
            provenance=ProcessingProvenance(
                producer_kind=ProducerKind.INFERENCE,
                producer_id="sam2plus",
                revision_id="draft-mask-1",
                recorded_at=T0 + timedelta(minutes=2),
            ),
        )
    )

    # Force-validate all drafts as one reading-order batch
    refs = validate_and_number_drafts(
        catalogue_client,
        FFID_Z200,
        reviewer_id="bob",
        recorded_at=T0 + timedelta(minutes=5),
        revision_prefix="force",
        force_validate_all=True,
    )
    # box_b is left of box_a in the same row band -> box_b gets roi00001, box_a gets roi00002
    by_box = {r.bbox: r for r in refs}
    assert by_box[box_b].identity.roiid == f"{FFID_Z200}__roi00001"
    assert by_box[box_a].identity.roiid == f"{FFID_Z200}__roi00002"

    # Both draft ids are retired and absent from current_roi_states
    cur = catalogue_client.current_roi_states(FFID_Z200)
    assert set(cur) == {f"{FFID_Z200}__roi00001", f"{FFID_Z200}__roi00002"}

    # Mask carried over to (roi00001, obj00001) with identical mask_sha256 and no new geometry row
    carried = catalogue_client.current_mask_states(f"{FFID_Z200}__roi00001")
    assert len(carried) == 1
    assert carried[0].objid == f"{SSID}__obj00001"
    assert carried[0].mask_sha256 == geom.mask_sha256
    assert put_geometry(catalogue_client, geom, site=SITE, ssid=SSID) is False

    # Now morphotype sees both numbered ROIs and 0 waiting drafts
    eligible2, waiting2 = select_morphotype_eligible(cur)
    assert len(eligible2) == 2 and waiting2 == []


# --- Task 1.4: object resolution & canonical ROI default ----------------------


def test_object_resolution_default_multi_object_reassigned_and_canonical(catalogue_client):
    _register_ff(catalogue_client, FFID_Z200, "Z200", offset_min=0)
    _register_ff(catalogue_client, FFID_Z100, "Z100", offset_min=10)

    r_z200 = f"{FFID_Z200}__roi00290"
    r_z100 = f"{FFID_Z100}__roi01241"
    obj_290 = f"{SSID}__obj00290"
    obj_999 = f"{SSID}__obj00999"

    # Default ROI writes no object_link record
    assert default_objid(r_z200) == obj_290
    assert resolve_roi_objects(catalogue_client, r_z200) == [obj_290]
    assert catalogue_client.list_object_links(roiid=r_z200) == []

    # Seed ROI states on both FFIDs
    for idx, (ffid, r_id, o_id) in enumerate(
        [(FFID_Z200, r_z200, obj_290), (FFID_Z100, r_z100, f"{SSID}__obj01241")]
    ):
        catalogue_client.write_roi_state(
            RoiStateRecord(
                identity=CatalogueIdentity(site=SITE, ssid=SSID, ffid=ffid, roiid=r_id, objid=o_id),
                action=CatalogueAction.CREATED,
                roi_class=RoiClass.TOOTH,
                bbox=BoundingBox(x1=10, y1=10, x2=50, y2=50),
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN, producer_id="alice",
                    revision_id=f"r-{idx}", recorded_at=T0,
                ),
            )
        )

    # Multi-object ROI resolves both its default and additional_object
    catalogue_client.create_object_link(
        ObjectLinkCreate(
            roiid=r_z200, objid=obj_999, kind=ObjectLinkKind.ADDITIONAL_OBJECT,
            decided_by="alice", decided_at=T0,
        )
    )
    assert resolve_roi_objects(catalogue_client, r_z200) == [obj_290, obj_999]

    # Late reassigned link keeps r_z100's roiid while associating it with obj_290
    catalogue_client.create_object_link(
        ObjectLinkCreate(
            roiid=r_z100, objid=obj_290, kind=ObjectLinkKind.REASSIGNED,
            decided_by="alice", decided_at=T0,
        )
    )
    assert resolve_roi_objects(catalogue_client, r_z100) == [obj_290]
    assert resolve_object_rois(catalogue_client, obj_290) == sorted([r_z200, r_z100])

    # Second reassigned link for same ROI without superseding is rejected by service
    with pytest.raises(CatalogueClientError):
        catalogue_client.create_object_link(
            ObjectLinkCreate(
                roiid=r_z100, objid=obj_999, kind=ObjectLinkKind.REASSIGNED,
                decided_by="alice", decided_at=T0,
            )
        )

    # Publish both ROIs: default canonical picks the most recently registered FFID (Z100)
    for idx, (ffid, r_id) in enumerate([(FFID_Z200, r_z200), (FFID_Z100, r_z100)]):
        catalogue_client.write_canonical_publication(
            CanonicalPublication(
                identity=CatalogueIdentity(site=SITE, ssid=SSID, ffid=ffid, roiid=r_id, objid=obj_290),
                roi_mark=0,
                resolved_margin=ResolvedMargin(top=2, right=2, bottom=2, left=2),
                crop_box=BoundingBox(x1=8, y1=8, x2=52, y2=52),
                files={"chip": PublishedFile(key=f"roi_chips/{SITE}/{SSID}/{r_id}.chip.png", sha256="a" * 64)},
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.SYSTEM, producer_id="pub",
                    revision_id=f"pub-{idx}", recorded_at=T0,
                ),
            )
        )
    assert resolve_canonical_roi(catalogue_client, obj_290) == r_z100

    # Explicit canonical link overrides default; reassigned ROI can also be canonical
    catalogue_client.create_object_link(
        ObjectLinkCreate(
            roiid=r_z100, objid=obj_290, kind=ObjectLinkKind.CANONICAL,
            decided_by="alice", decided_at=T0,
        )
    )
    assert resolve_canonical_roi(catalogue_client, obj_290) == r_z100

    # Second current canonical link for same objid is rejected
    with pytest.raises(CatalogueClientError):
        catalogue_client.create_object_link(
            ObjectLinkCreate(
                roiid=r_z200, objid=obj_290, kind=ObjectLinkKind.CANONICAL,
                decided_by="alice", decided_at=T0,
            )
        )
