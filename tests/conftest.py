"""Shared pytest fixtures for ``ichthyoflow`` tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _catalogue_helper import build_in_process_catalogue


@pytest.fixture
def catalogue_client(tmp_path: Path):
    """An ``IchthyolithImprovClient`` backed by an isolated in-process ``ichthyolith-db`` service."""
    factory, tc, _ = build_in_process_catalogue(tmp_path / "ichthyolith_db")
    with tc:
        yield factory()
