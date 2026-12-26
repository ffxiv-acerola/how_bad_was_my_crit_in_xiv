"""Shared test configuration and rotation fixtures."""

import os
import tempfile
from pathlib import Path

import pytest

from fflogs_rotation.base import BuffQuery

_test_storage = tempfile.TemporaryDirectory()
os.environ.update(
    {
        "FFLOGS_TOKEN": "test-token",
        "DB_URI": str(Path(_test_storage.name) / "reports.db"),
        "BLOB_URI": str(Path(_test_storage.name) / "blobs"),
        "DASH_CACHE_DIR": str(Path(_test_storage.name) / "dash-cache"),
        "DASH_DEBUG": "false",
        "PYTHON_DOTENV_DISABLED": "1",
    }
)


@pytest.fixture
def mock_buff_query(monkeypatch):
    def mock_gql_query(*args, **kwargs):
        return {}

    monkeypatch.setattr(BuffQuery, "gql_query", mock_gql_query)

    def mock_report_start_time(*args, **kwargs):
        return 0

    monkeypatch.setattr(BuffQuery, "_get_report_start_time", mock_report_start_time)
