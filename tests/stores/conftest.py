import pytest

from ichthyoflow.stores.registry import OpsLedger
from stores_fixture import register_fixture_ffid


@pytest.fixture
def ledger(tmp_path):
    ops = OpsLedger.sqlite(tmp_path / "ops.sqlite")
    ops.create_tables()
    return ops


@pytest.fixture
def registered_catalogue(catalogue_client):
    register_fixture_ffid(catalogue_client)
    return catalogue_client
