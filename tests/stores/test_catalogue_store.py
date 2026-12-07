"""ichthyoflow <-> ichthyolith-db service integration tests (tasks 3.1, 3.4, 3.5, 4.2, 4.4)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ichthyoflow.core.ids import draft_id
from ichthyoflow.core.masks import from_bitmap
from ichthyoflow.core.numbering import NumberingHistory, build_token_roi_records
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
    MaskStateRecord,
    ModelRef,
    ModelRegistration,
    ModelTask,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiClass,
    RoiStateRecord,
    RoiStateRef,
)
from ichthyoflow.stores.catalogue import (
    CatalogueClientError,
    get_geometry,
    put_geometry,
    require_fullframe,
)
from stores_fixture import FFID, SITE, SSID

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
BOX = BoundingBox(x1=100, y1=60, x2=200, y2=120)
ROIID = f"{FFID}__roi00001"
OBJID = f"{SSID}__obj00001"
IDENTITY = CatalogueIdentity(site=SITE, ssid=SSID, ffid=FFID, roiid=ROIID, objid=OBJID)
MODEL = ModelRef(name="yolo26s.pt", sha256="a" * 64)


@pytest.fixture(autouse=True)
def _register_test_model(registered_catalogue):
    if registered_catalogue.get_model(MODEL.sha256) is None:
        registered_catalogue.register_model(
            ModelRegistration(
                name=MODEL.name,
                sha256=MODEL.sha256,
                size_bytes=1024,
                s3_key=f"models/{MODEL.name}",
                task=ModelTask.DETECTOR,
                framework="sati",
            )
        )


def _prov(rev: str, kind=ProducerKind.INFERENCE, minutes: int = 0, parent: str | None = None):
    return ProcessingProvenance(
        producer_kind=kind,
        producer_id="yolo26s" if kind is ProducerKind.INFERENCE else "reviewer-a",
        revision_id=rev,
        recorded_at=T0 + timedelta(minutes=minutes),
        parent_revision_id=parent,
        model_ref=MODEL if kind is ProducerKind.INFERENCE else None,
    )


def _roi_state(
    rev: str,
    kind=ProducerKind.INFERENCE,
    *,
    identity=IDENTITY,
    action=CatalogueAction.INFERRED,
    box=BOX,
    roi_class=RoiClass.TOOTH,
    minutes: int = 0,
    parent: str | None = None,
) -> RoiStateRecord:
    return RoiStateRecord(
        identity=identity,
        action=action,
        roi_class=roi_class,
        bbox=box,
        confidence=0.9 if kind is ProducerKind.INFERENCE else None,
        parent_roi_revision_id=parent,
        provenance=_prov(rev, kind, minutes, parent),
    )


def test_fullframe_lineage_is_enforced_and_visible_through_client(registered_catalogue):
    ff = require_fullframe(registered_catalogue, FFID)
    assert (ff.site, ff.ssid, ff.ffid, ff.width) == (SITE, SSID, FFID, 4691)

    sections = registered_catalogue.list_slide_sections(site=SITE, core_hole="B")
    assert [s.ssid for s in sections] == [SSID]

    with pytest.raises(LookupError, match="not registered"):
        require_fullframe(registered_catalogue, f"{SSID}_Z150")


def test_service_allocates_marks_and_retries_deduplicate(registered_catalogue):
    payload = _roi_state("rev-1")
    first = registered_catalogue.write_roi_state(payload)
    retry = registered_catalogue.write_roi_state(payload)

    assert first.mark == 0
    assert retry.mark == first.mark
    assert retry.data_hash == first.data_hash

    rows = registered_catalogue.roi_states(ROIID)
    assert len(rows) == 1
    assert (rows[0].entity_id, rows[0].roi_mark, rows[0].site, rows[0].x2) == (ROIID, 0, SITE, 200)

    envs = registered_catalogue.provenance(ROIID, kind=RecordType.ROI_STATE, data_hash=rows[0].data_hash)
    assert len(envs) == 1
    assert envs[0]["data"]["roi_mark"] == 0


def test_distinct_revisions_receive_increasing_marks_and_human_outranks_inference(registered_catalogue):
    m0 = registered_catalogue.write_roi_state(_roi_state("rev-1", minutes=0))
    m1 = registered_catalogue.write_roi_state(
        _roi_state(
            "rev-2",
            ProducerKind.HUMAN,
            action=CatalogueAction.CORRECTED,
            box=BoundingBox(x1=98, y1=60, x2=200, y2=121),
            minutes=1,
            parent="rev-1",
        )
    )
    m2 = registered_catalogue.write_roi_state(_roi_state("rev-3", minutes=2))

    assert (m0.mark, m1.mark, m2.mark) == (0, 1, 2)
    cur = registered_catalogue.current_roi_state(ROIID)
    assert cur is not None and cur.revision_id == "rev-2" and cur.roi_mark == 1
    assert len(registered_catalogue.roi_states(ROIID)) == 3
    assert registered_catalogue.has_human_state(FFID) is True


def test_writes_for_unregistered_fullframe_are_rejected(registered_catalogue):
    other = CatalogueIdentity(
        site=SITE, ssid=SSID, ffid=f"{SSID}_Z150", roiid=f"{SSID}_Z150__roi00001", objid=OBJID
    )
    with pytest.raises(CatalogueClientError):
        registered_catalogue.write_roi_state(_roi_state("rev-x", identity=other))


def test_draft_state_round_trips_under_draft_id(registered_catalogue):
    draft = DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=draft_id(FFID, BOX))
    alloc = registered_catalogue.write_roi_state(_roi_state("rev-d", identity=draft))
    assert alloc.mark == 0
    row = registered_catalogue.current_roi_state(draft.draft_id)
    assert row is not None and row.roiid is None and row.objid is None


def test_mask_geometry_and_mask_state_through_service(registered_catalogue):
    bmp = np.zeros((40, 50), dtype=bool)
    bmp[5:30, 10:45] = True
    bmp[0, 20] = bmp[39, 20] = bmp[20, 0] = bmp[20, 49] = True
    geom = from_bitmap(FFID, bmp, origin=(110, 70))

    assert put_geometry(registered_catalogue, geom, site=SITE, ssid=SSID) is True
    assert put_geometry(registered_catalogue, geom, site=SITE, ssid=SSID) is False
    assert get_geometry(registered_catalogue, geom.mask_sha256) == geom

    roi_alloc = registered_catalogue.write_roi_state(_roi_state("rev-1"))
    ref = RoiStateRef(identity=IDENTITY, roi_revision_id="rev-1", roi_mark=int(roi_alloc.mark or 0), bbox=BOX)
    m1 = registered_catalogue.write_mask_state(
        MaskStateRecord(roi=ref, mask_sha256=geom.mask_sha256, provenance=_prov("m-1"))
    )
    m2 = registered_catalogue.write_mask_state(
        MaskStateRecord(
            roi=ref,
            mask_sha256=geom.mask_sha256,
            parent_mask_revision_id="m-1",
            provenance=_prov("m-2", ProducerKind.HUMAN, minutes=1, parent="m-1"),
        )
    )
    assert (m1.mark, m2.mark) == (0, 1)
    [cur] = registered_catalogue.current_mask_states(ROIID)
    assert (cur.revision_id, cur.review_status, cur.roi_mask_mark) == ("m-2", "verified", 1)


def test_retry_after_partial_write_reconciles_without_duplication(registered_catalogue, ledger):
    op = ledger.begin_operation(
        f"commit:{ROIID}",
        kind="commit_roi_revision",
        target=ROIID,
        detail={"revision_id": "rev-7", "recorded_at": T0.isoformat()},
    )

    def commit(detail):
        rec = RoiStateRecord(
            identity=IDENTITY,
            action=CatalogueAction.INFERRED,
            roi_class=RoiClass.TOOTH,
            bbox=BOX,
            confidence=0.9,
            provenance=ProcessingProvenance(
                producer_kind=ProducerKind.INFERENCE,
                producer_id="yolo26s",
                revision_id=detail["revision_id"],
                recorded_at=datetime.fromisoformat(detail["recorded_at"]),
                model_ref=MODEL,
            ),
        )
        return registered_catalogue.write_roi_state(rec)

    alloc1 = commit(op.detail)
    ledger.fail_operation(op.op_id, "crashed before marking complete")

    [pending] = ledger.incomplete_operations()
    resumed = ledger.begin_operation(pending.op_id, kind=pending.kind, target=pending.target)
    alloc2 = commit(resumed.detail)
    ledger.complete_operation(resumed.op_id)

    assert alloc1.mark == alloc2.mark == 0
    assert len(registered_catalogue.roi_states(ROIID)) == 1
    assert ledger.incomplete_operations() == []


def test_token_roi_reserves_number_and_is_excluded_from_current_states(registered_catalogue):
    created, deleted = build_token_roi_records(
        site=SITE,
        ssid=SSID,
        ffid=FFID,
        number=1178,
        revision_prefix="tok",
        producer_id="automorph-import",
        recorded_at=T0,
    )
    registered_catalogue.write_roi_states([created, deleted])
    assert registered_catalogue.current_roi_states(FFID) == {}
    history = NumberingHistory.from_summary(registered_catalogue.numbering_history(SSID))
    assert history.next_free() == 1179
