"""Shared fixtures for crit_app_v2 tests."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from crit_app_v2.db import connection
from crit_app_v2.db.schema import create_tables


@pytest.fixture
def app_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Create the production schema in a temporary database and point the app at it."""
    database_path = tmp_path / "test.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    with closing(sqlite3.connect(database_path)) as db_connection:
        create_tables(db_connection)
    return database_path


@pytest.fixture
def query_database(app_database: Path) -> Callable[..., list[tuple]]:
    """Return a helper that runs a read query against the temporary database."""

    def _query(sql: str, params: tuple = ()) -> list[tuple]:
        """Run ``sql`` and return all rows."""
        with closing(sqlite3.connect(app_database)) as db_connection:
            return db_connection.execute(sql, params).fetchall()

    return _query
