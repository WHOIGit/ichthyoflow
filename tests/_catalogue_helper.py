"""Shared in-process ``ichthyolith-db`` test helper for ``ichthyoflow`` tests."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from amplify_db_utils import DuckDBParquetConfig
from fastapi.testclient import TestClient
from ichthyolith_db.client import IchthyolithImprovClient
from ichthyolith_db.service.app import create_ichthyolith_app
from ichthyolith_db.service.init import init_catalogue
from ichthyolith_db.service.plugins import ICHTHYOLITH_PLUGIN_NAMES, register_improv_extensions
from improv.config import ImprovConfig, build_parsers, build_plugins

TEST_TOKEN = "ichthyoflow-test-token"


def build_in_process_catalogue(
    root: Path,
) -> tuple[Callable[[], IchthyolithImprovClient], TestClient, ImprovConfig]:
    """Stand up an isolated in-process ``ichthyolith-db`` FastAPI app and client factory."""
    register_improv_extensions()
    cfg = ImprovConfig(
        db_config=DuckDBParquetConfig(root=str(root / "columnar")),
        database_url=f"sqlite:///{root / 'catalogue.sqlite'}",
        api_token=TEST_TOKEN,
        plugins=build_plugins(list(ICHTHYOLITH_PLUGIN_NAMES)),
        parsers=build_parsers(["ichthyolith"]),
    )
    init_catalogue(cfg)
    app = create_ichthyolith_app(cfg)
    tc = TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"})

    def factory() -> IchthyolithImprovClient:
        return IchthyolithImprovClient(_client=tc)

    return factory, tc, cfg
