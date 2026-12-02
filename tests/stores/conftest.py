import pytest
from stores_fixture import register_fixture_ffid

from ichthyoflow.stores.catalogue import Catalogue
from ichthyoflow.stores.registry import Registry


@pytest.fixture
def registry(tmp_path):
    reg = Registry.sqlite(tmp_path / "oltp.sqlite")
    reg.create_tables()
    return reg


@pytest.fixture
def catalogue(tmp_path, registry):
    register_fixture_ffid(registry)
    return Catalogue.provision(tmp_path / "columnar", registry)
