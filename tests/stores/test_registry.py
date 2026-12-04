"""Operational SQL ledger tests: operations, reconciliation, Label Studio ledger (tasks 3.3, 3.5)."""

import pytest
from sqlalchemy import inspect

from ichthyoflow.stores.registry import DuplicateExport, OperationError, OperationStatus


def test_ops_ledger_contains_only_operational_tables(ledger):
    tables = set(inspect(ledger.engine).get_table_names())
    assert tables == {"operation", "review_dispatch", "review_import"}
    # Reference lineage belongs exclusively to ichthyolith-db
    assert not (tables & {"site", "sample", "slide_section", "fullframe", "object_link"})


def test_operation_lifecycle_and_reconciliation_worklist(ledger):
    ledger.begin_operation(
        "ingest:F", kind="ingest_fullframe", target="F", detail={"revision_id": "rev-1"}
    )
    assert [o.op_id for o in ledger.incomplete_operations()] == ["ingest:F"]
    ledger.complete_operation("ingest:F")
    assert ledger.incomplete_operations() == []


def test_resuming_an_operation_keeps_its_detail(ledger):
    ledger.begin_operation("op", kind="k", target="t", detail={"revision_id": "rev-1"})
    ledger.fail_operation("op", "boom")
    resumed = ledger.begin_operation("op", kind="k", target="t", detail={"revision_id": "rev-NEW"})
    assert resumed.detail == {"revision_id": "rev-1"}  # retry reuses the original ids
    assert (resumed.attempts, resumed.status, resumed.error) == (2, OperationStatus.PENDING, None)


def test_operation_id_cannot_be_reused_for_other_work(ledger):
    ledger.begin_operation("op", kind="k", target="t")
    with pytest.raises(OperationError):
        ledger.begin_operation("op", kind="k", target="other")


def test_repeated_export_checksum_is_detected(ledger):
    ledger.begin_operation("imp1", kind="import_roi_review", target="exp")
    ledger.record_import(
        import_id="i1",
        export_sha256="a" * 64,
        export_key="exports/1.json",
        ls_project_id="20",
        op_id="imp1",
    )
    with pytest.raises(DuplicateExport) as caught:
        ledger.record_import(
            import_id="i2",
            export_sha256="a" * 64,
            export_key="exports/1-again.json",
            ls_project_id="20",
            op_id="imp1",
        )
    assert caught.value.prior_import_id == "i1"


def test_dispatch_is_recorded_once(ledger):
    kw = dict(
        dispatch_id="d1",
        record_type="roi_state",
        target_revision_id="rev-1",
        entity_id="e",
        ls_project_id="20",
        ls_task_id="7",
    )
    ledger.record_dispatch(**kw)
    assert ledger.record_dispatch(**kw).dispatch_id == "d1"
