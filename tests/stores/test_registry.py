"""SQL registry: lineage registration, operations, Label Studio ledger (tasks 3.1-3.3)."""

from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from ichthyoflow.stores.registry import (
    DuplicateExport,
    Fullframe,
    OperationStatus,
    RegistrationError,
    expected_ssid,
)

from stores_fixture import FFID, SITE, SSID, register_fixture_ffid


def test_registering_a_fullframe_creates_its_lineage(registry):
    row = register_fixture_ffid(registry)
    assert (row.ffid, row.ssid, row.width) == (FFID, SSID, 4691)
    assert registry.site_of(SSID) == SITE
    assert [f.ffid for f in registry.fullframes_of(SSID)] == [FFID]


def test_reregistering_identical_facts_is_idempotent(registry):
    register_fixture_ffid(registry)
    assert register_fixture_ffid(registry).ffid == FFID


def test_conflicting_reregistration_is_refused(registry):
    register_fixture_ffid(registry)
    with pytest.raises(RegistrationError, match="different facts"):
        register_fixture_ffid(registry, width=9999)


def test_ffid_must_be_ssid_plus_zoom(registry):
    with pytest.raises(RegistrationError, match="ssid"):
        register_fixture_ffid(registry, ffid=f"{SSID}_Z150")  # zoom says Z200


def test_ssid_without_internal_id():
    assert expected_ssid("TN449-3GC", "104-106cm", "N1of1", None) == "TN449-3GC__104-106cm__N1of1"


def test_foreign_keys_bind_ffid_to_a_registered_ssid(registry):
    with pytest.raises(IntegrityError):
        with registry.session() as s:
            s.add(Fullframe(ffid="X_Z200", ssid="unregistered", zoom="Z200", instrument="i",
                            acquired_at=datetime(2025, 1, 1, tzinfo=timezone.utc), width=1, height=1, ff_key="k"))


def test_require_fullframe_refuses_unregistered(registry):
    with pytest.raises(RegistrationError, match="not registered"):
        registry.require_fullframe(FFID)


# --- operations ----------------------------------------------------------------------

def test_operation_lifecycle_and_reconciliation_worklist(registry):
    registry.begin_operation("ingest:F", kind="ingest_fullframe", target="F", detail={"revision_id": "rev-1"})
    assert [o.op_id for o in registry.incomplete_operations()] == ["ingest:F"]
    registry.complete_operation("ingest:F")
    assert registry.incomplete_operations() == []


def test_resuming_an_operation_keeps_its_detail(registry):
    registry.begin_operation("op", kind="k", target="t", detail={"revision_id": "rev-1"})
    registry.fail_operation("op", "boom")
    resumed = registry.begin_operation("op", kind="k", target="t", detail={"revision_id": "rev-NEW"})
    assert resumed.detail == {"revision_id": "rev-1"}  # the retry reuses the original ids
    assert (resumed.attempts, resumed.status, resumed.error) == (2, OperationStatus.PENDING, None)


def test_operation_id_cannot_be_reused_for_other_work(registry):
    registry.begin_operation("op", kind="k", target="t")
    with pytest.raises(RegistrationError):
        registry.begin_operation("op", kind="k", target="other")


# --- Label Studio ledger ---------------------------------------------------------------

def test_repeated_export_checksum_is_detected(registry):
    registry.begin_operation("imp1", kind="import_roi_review", target="exp")
    registry.record_import(import_id="i1", export_sha256="a" * 64, export_key="exports/1.json",
                           ls_project_id="20", op_id="imp1")
    with pytest.raises(DuplicateExport) as caught:
        registry.record_import(import_id="i2", export_sha256="a" * 64, export_key="exports/1-again.json",
                               ls_project_id="20", op_id="imp1")
    assert caught.value.prior_import_id == "i1"


def test_dispatch_is_recorded_once(registry):
    kw = dict(dispatch_id="d1", record_type="roi_state", target_revision_id="rev-1", entity_id="e",
              ls_project_id="20", ls_task_id="7")
    registry.record_dispatch(**kw)
    assert registry.record_dispatch(**kw).dispatch_id == "d1"


def test_missing_fact_can_be_filled_in_later_but_not_changed(registry):
    register_fixture_ffid(registry)  # first ingest: no height export available yet
    row = register_fixture_ffid(registry, heightmap_key="fullframe_heightmaps/ODP-1260/x.heightmap.npz")
    assert row.heightmap_key == "fullframe_heightmaps/ODP-1260/x.heightmap.npz"
    with pytest.raises(RegistrationError):
        register_fixture_ffid(registry, heightmap_key="fullframe_heightmaps/ODP-1260/other.npz")


def test_focus_area_is_part_of_the_ffid(registry):
    row = register_fixture_ffid(registry, ffid=f"{SSID}_fa1_Z200", focus_area=1)
    assert row.focus_area == 1
    with pytest.raises(RegistrationError):
        register_fixture_ffid(registry, ffid=f"{SSID}_fa2_Z200", focus_area=1)
