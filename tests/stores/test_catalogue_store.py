"""Columnar catalogue on improv: envelopes + index tables, precedence, geometry (tasks 4.1, 4.2, 4a.3, 3.4)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ichthyoflow.core.keys import draft_id
from ichthyoflow.core.masks import from_bitmap
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiStateRef,
)
from ichthyoflow.schemas.ingestion import RoiClass, RoiRevisionInput
from ichthyoflow.schemas.masks_features import MaskRevisionInput, MaskTarget, ObjectMask
from ichthyoflow.stores.catalogue import Catalogue, GeometryConflict, MaskGeometryRow
from ichthyoflow.stores.registry import RegistrationError

from stores_fixture import FFID, SITE, SSID

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
BOX = BoundingBox(x1=100, y1=60, x2=200, y2=120)
ROIID = f"{FFID}__roi00001"
IDENTITY = CatalogueIdentity(site=SITE, ssid=SSID, ffid=FFID, roiid=ROIID, objid=f"{SSID}__obj00001")


def prov(rev: str, kind=ProducerKind.INFERENCE, minutes=0, parent=None) -> ProcessingProvenance:
    return ProcessingProvenance(
        producer_kind=kind, producer_id="yolo26s" if kind is ProducerKind.INFERENCE else "reviewer-a",
        revision_id=rev, recorded_at=T0 + timedelta(minutes=minutes), parent_revision_id=parent,
        model_id="yolo26s" if kind is ProducerKind.INFERENCE else None,
    )


def roi_state(rev, mark, kind=ProducerKind.INFERENCE, *, identity=IDENTITY, action=CatalogueAction.INFERRED,
              box=BOX, roi_class=RoiClass.TOOTH, minutes=0, parent=None):
    return RoiRevisionInput(
        identity=identity, roi_mark=mark, roi_revision_id=rev, parent_roi_revision_id=parent, action=action,
        roi_class=roi_class, bbox=box, confidence=0.9 if kind is ProducerKind.INFERENCE else None,
        provenance=prov(rev, kind, minutes, parent),
    )


# --- envelopes and index rows (4.2) --------------------------------------------------------

def test_append_writes_envelope_and_index_row_that_round_trip(catalogue):
    payload = roi_state("rev-1", 0)
    [row] = catalogue.append(RecordType.ROI_STATE, payload)
    assert (row["entity_id"], row["roiid"], row["site"], row["x2"], row["confidence"]) == (ROIID, ROIID, SITE, 200, 0.9)
    [stored] = catalogue.roi_states(ROIID)
    assert catalogue.payload(RecordType.ROI_STATE, stored) == payload


def test_retried_append_deduplicates_to_one_envelope_and_one_row(catalogue):
    payload = roi_state("rev-1", 0)
    catalogue.append(RecordType.ROI_STATE, payload)
    catalogue.append(RecordType.ROI_STATE, payload)  # the orchestrator retried after a later failure
    assert len(catalogue.roi_states(ROIID)) == 1
    from improv.store.provenance import get_provenance_by_kind
    envs = get_provenance_by_kind(catalogue.store, ROIID, "roi_state", parsers=[], instrument_hint="keyence-vhx7000")
    assert len(envs) == 1


def test_writes_require_a_registered_fullframe(catalogue):
    other = CatalogueIdentity(site=SITE, ssid=SSID, ffid=f"{SSID}_Z150", roiid=f"{SSID}_Z150__roi00001",
                              objid=f"{SSID}__obj00001")
    with pytest.raises(RegistrationError):
        catalogue.append(RecordType.ROI_STATE, roi_state("rev-x", 0, identity=other))


def test_wrong_payload_type_is_refused(catalogue):
    with pytest.raises(TypeError):
        catalogue.append(RecordType.MASK_STATE, roi_state("rev-1", 0))


# --- drafts ------------------------------------------------------------------------------------

def test_draft_states_live_under_the_draft_id(catalogue):
    draft = DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=draft_id(FFID, BOX))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-d", 0, identity=draft))
    row = catalogue.current_roi_state(draft.draft_id)
    assert row["roiid"] is None and row["objid"] is None and row["entity_id"].endswith("__draft_0064003c00c80078")


def test_validation_carries_the_draft_state_to_the_roiid(catalogue):
    draft = DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=draft_id(FFID, BOX))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-d", 0, identity=draft))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-v", 0, ProducerKind.HUMAN, action=CatalogueAction.ACCEPTED,
                                                     minutes=5, parent="rev-d"))
    catalogue.register_roi_image(ROIID)
    assert catalogue.current_roi_state(ROIID)["parent_revision_id"] == "rev-d"
    [image] = catalogue.images([ROIID])
    assert (image.parent_image_id, image.roi_index) == (FFID, 1)


# --- precedence (4.1) --------------------------------------------------------------------------

def test_human_state_outranks_later_inference(catalogue):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-2", 1, ProducerKind.HUMAN, action=CatalogueAction.CORRECTED,
                                                     box=BoundingBox(x1=98, y1=60, x2=200, y2=121), minutes=1))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-3", 2, minutes=2))  # re-detection, later and higher mark
    assert catalogue.current_roi_state(ROIID)["revision_id"] == "rev-2"
    assert len(catalogue.roi_states(ROIID)) == 3  # nothing mutated or dropped
    assert catalogue.next_roi_mark(ROIID) == 3


def test_without_human_states_the_highest_mark_wins(catalogue):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-2", 1, minutes=1))
    assert catalogue.current_roi_state(ROIID)["revision_id"] == "rev-2"


def test_class_only_correction_keeps_the_box(catalogue):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-2", 1, ProducerKind.HUMAN, action=CatalogueAction.CORRECTED,
                                                     roi_class=RoiClass.FRAGMENT, minutes=1, parent="rev-1"))
    cur = catalogue.current_roi_state(ROIID)
    assert (cur["roi_class"], cur["x1"], cur["y1"], cur["x2"], cur["y2"]) == ("fragment", 100, 60, 200, 120)


def test_deletion_is_a_state_without_a_box(catalogue):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-2", 1, ProducerKind.HUMAN, action=CatalogueAction.DELETED,
                                                     box=None, minutes=1, parent="rev-1"))
    cur = catalogue.current_roi_state(ROIID)
    assert cur["action"] == "deleted" and cur["x1"] is None


def test_split_keeps_predecessor_and_names_it_as_parent(catalogue):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    halves = []
    for n, box in ((2, BoundingBox(x1=100, y1=60, x2=150, y2=120)), (3, BoundingBox(x1=150, y1=60, x2=200, y2=120))):
        ident = CatalogueIdentity(site=SITE, ssid=SSID, ffid=FFID, roiid=f"{FFID}__roi0000{n}", objid=f"{SSID}__obj0000{n}")
        catalogue.append(RecordType.ROI_STATE, roi_state(f"rev-s{n}", 0, ProducerKind.HUMAN, identity=ident,
                                                         action=CatalogueAction.SPLIT, box=box, minutes=1, parent="rev-1"))
        halves.append(catalogue.current_roi_state(ident.roiid))
    assert all(h["parent_revision_id"] == "rev-1" and h["action"] == "split" for h in halves)
    assert catalogue.current_roi_state(ROIID)["revision_id"] == "rev-1"
    assert set(catalogue.current_roi_states(FFID)) == {ROIID, f"{FFID}__roi00002", f"{FFID}__roi00003"}


# --- masks and geometry (4a.3) --------------------------------------------------------------------

def _geometry():
    bitmap = np.zeros((40, 50), dtype=bool)
    bitmap[5:30, 10:45] = True
    bitmap[0, 20] = bitmap[39, 20] = bitmap[20, 0] = bitmap[20, 49] = True
    return from_bitmap(FFID, bitmap, origin=(110, 70))


def mask_state(rev, mark, sha, kind=ProducerKind.INFERENCE, parent=None, minutes=0):
    ref = RoiStateRef(identity=IDENTITY, roi_revision_id="rev-1", roi_mark=0, bbox=BOX)
    return MaskRevisionInput(
        target=MaskTarget(roi=ref), roi_mask_mark=mark, mask_revision_id=rev, parent_mask_revision_id=parent,
        masks=[ObjectMask(objid=IDENTITY.objid, mask_sha256=sha)], provenance=prov(rev, kind, minutes),
    )


def test_verifying_an_unchanged_mask_appends_a_state_but_no_geometry(catalogue):
    geom = _geometry()
    assert catalogue.put_geometry(geom, site=SITE, ssid=SSID) is True
    catalogue.append(RecordType.MASK_STATE, mask_state("m-1", 0, geom.mask_sha256))
    assert catalogue.put_geometry(geom, site=SITE, ssid=SSID) is False  # reviewer accepted it unchanged
    catalogue.append(RecordType.MASK_STATE, mask_state("m-2", 1, geom.mask_sha256, ProducerKind.HUMAN, parent="m-1",
                                                       minutes=1))
    assert len(list(catalogue.store.read("mask_geometry"))) == 1
    [cur] = catalogue.current_mask_states(ROIID)
    assert (cur["revision_id"], cur["review_status"], cur["parent_revision_id"]) == ("m-2", "verified", "m-1")
    assert catalogue.geometry(geom.mask_sha256) == geom


def test_concurrent_identical_geometry_appends_collapse(catalogue):
    geom = _geometry()
    row = MaskGeometryRow(mask_sha256=geom.mask_sha256, mask_hash=geom.mask_hash, site=SITE, ssid=SSID, ffid=FFID,
                          x1=geom.mbox.x1, y1=geom.mbox.y1, x2=geom.mbox.x2, y2=geom.mbox.y2,
                          area_px=geom.area_px, encoding="coco_rle:v1", rle=geom.rle).model_dump()
    catalogue.store.write("mask_geometry", [row])
    catalogue.store.write("mask_geometry", [row])  # two writers both saw it absent
    assert catalogue.geometry_row(geom.mask_sha256) == row


def test_mismatched_stored_geometry_is_rejected(catalogue):
    geom = _geometry()
    bad = MaskGeometryRow(mask_sha256=geom.mask_sha256, mask_hash=geom.mask_hash, site=SITE, ssid=SSID, ffid=FFID,
                          x1=0, y1=0, x2=geom.width, y2=geom.height, area_px=geom.area_px,
                          encoding="coco_rle:v1", rle=geom.rle).model_dump()
    catalogue.store.write("mask_geometry", [bad])
    with pytest.raises(GeometryConflict):
        catalogue.put_geometry(geom, site=SITE, ssid=SSID)
    with pytest.raises(GeometryConflict):
        catalogue.geometry(geom.mask_sha256)


# --- skip flag support, setup ------------------------------------------------------------------------

def test_has_human_state(catalogue):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    assert not catalogue.has_human_state(FFID)
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-2", 1, ProducerKind.HUMAN, action=CatalogueAction.ACCEPTED))
    assert catalogue.has_human_state(FFID)


def test_open_finds_provisioned_tables_and_refuses_empty_roots(catalogue, tmp_path, registry):
    catalogue.append(RecordType.ROI_STATE, roi_state("rev-1", 0))
    reopened = Catalogue.open(tmp_path / "columnar", registry)
    assert reopened.current_roi_state(ROIID)["revision_id"] == "rev-1"
    with pytest.raises(RuntimeError):
        Catalogue.open(tmp_path / "empty", registry)


def test_fullframe_image_registration_is_idempotent(catalogue):
    catalogue.register_fullframe_image(FFID)
    catalogue.register_fullframe_image(FFID)
    assert len(list(catalogue.store.read("images", filters={"image_id": FFID}))) == 1


# --- reconciliation after a partial write (3.4) ---------------------------------------------------

def test_retry_after_partial_write_reuses_ids_and_duplicates_nothing(catalogue, registry):
    op = registry.begin_operation(f"commit:{ROIID}", kind="commit_roi_revision", target=ROIID,
                                  detail={"revision_id": "rev-7", "recorded_at": T0.isoformat(), "roi_mark": 0})

    def commit(detail):
        payload = RoiRevisionInput(
            identity=IDENTITY, roi_mark=detail["roi_mark"], roi_revision_id=detail["revision_id"],
            action=CatalogueAction.INFERRED, roi_class=RoiClass.TOOTH, bbox=BOX, confidence=0.9,
            provenance=ProcessingProvenance(producer_kind=ProducerKind.INFERENCE, producer_id="yolo26s",
                                            revision_id=detail["revision_id"],
                                            recorded_at=datetime.fromisoformat(detail["recorded_at"])),
        )
        catalogue.append(RecordType.ROI_STATE, payload)

    commit(op.detail)  # the columnar write succeeded ...
    registry.fail_operation(op.op_id, "crashed before marking complete")  # ... but the run died

    [pending] = registry.incomplete_operations()
    resumed = registry.begin_operation(pending.op_id, kind=pending.kind, target=pending.target)
    commit(resumed.detail)  # the retry rebuilds the identical payload from the stored ids
    registry.complete_operation(resumed.op_id)

    assert len(catalogue.roi_states(ROIID)) == 1
    assert registry.incomplete_operations() == []


# --- batching and numbering history ----------------------------------------------------------------

def _ident(n):
    return CatalogueIdentity(site=SITE, ssid=SSID, ffid=FFID, roiid=f"{FFID}__roi{n:05d}", objid=f"{SSID}__obj{n:05d}")


def test_append_many_writes_one_file_per_table(catalogue, tmp_path):
    payloads = [roi_state(f"rev-{n}", 0, identity=_ident(n)) for n in (1, 2, 4, 10)]
    rows = catalogue.append_many(RecordType.ROI_STATE, payloads)
    assert len(rows) == 4 and len(catalogue.current_roi_states(FFID)) == 4
    index_files = list((tmp_path / "columnar" / "roi_state").rglob("*.parquet"))
    assert len(index_files) == 1


def test_numbering_history_counts_gaps_as_used(catalogue):
    catalogue.append_many(RecordType.ROI_STATE, [roi_state(f"rev-{n}", 0, identity=_ident(n)) for n in (1, 2, 4, 10)])
    history = catalogue.numbering_history(SSID)
    assert history.next_free() == 11
    assert catalogue.numbering_history(SSID, automorph_series_lengths=[40]).next_free() == 41
