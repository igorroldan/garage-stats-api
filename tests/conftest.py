"""Shared fixtures: build a fresh OLTP database and OBT snapshot in a temp folder.

Tests never read or write the real data/ folder.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import queries
from app.main import app
from job import build_obt, seed_db


@pytest.fixture(scope="session")
def built_paths(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Run the real pipeline (seed + build_obt) once per test session. Returns (db, parquet)."""
    folder = tmp_path_factory.mktemp("data")
    db_path = folder / "garage_saas.db"
    parquet_path = folder / "garage_stats_obt.parquet"
    seed_db.main(db_path)
    build_obt.build_obt(db_path, parquet_path)
    return db_path, parquet_path


@pytest.fixture
def client(built_paths: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """API client reading the freshly built snapshot."""
    monkeypatch.setattr(queries, "PARQUET_PATH", built_paths[1])
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client_without_dataset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """API client whose Parquet path points to a file that does not exist."""
    monkeypatch.setattr(queries, "PARQUET_PATH", tmp_path / "missing.parquet")
    with TestClient(app) as test_client:
        yield test_client
