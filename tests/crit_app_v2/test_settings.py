"""Tests for v2 runtime configuration loading and validation."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from crit_app_v2 import config


@pytest.fixture
def isolated_project(tmp_path: Path) -> Path:
    """Copy the settings module into a temporary project."""
    project = tmp_path / "project"
    package = project / "isolated"
    package.mkdir(parents=True)
    shutil.copyfile(Path(config.__file__), package / "settings.py")
    return project


def _run_settings(
    project: Path, values: dict[str, str], code: str = "import isolated.settings"
) -> subprocess.CompletedProcess[str]:
    """Import an isolated settings module with a controlled environment."""
    environment = os.environ.copy()
    for name in ("FFLOGS_TOKEN", "DB_URI", "BLOB_URI", "DASH_DEBUG", "PYTHON_DOTENV_DISABLED"):
        environment.pop(name, None)
    environment.update(values)
    environment["PYTHONPATH"] = str(project)
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=project.parent,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "name",
    ["FFLOGS_TOKEN", "DB_URI", "BLOB_URI", "DASH_DEBUG"],
    ids=["token", "database", "blobs", "debug"],
)
@pytest.mark.parametrize("value", [None, "  "], ids=["missing", "blank"])
def test_required_settings(isolated_project: Path, name: str, value: str | None) -> None:
    """Reject missing and blank settings without revealing the token."""
    values = {
        "FFLOGS_TOKEN": "private-token",
        "DB_URI": "/tmp/reports.db",
        "BLOB_URI": "/tmp/blobs",
        "DASH_DEBUG": "true",
    }
    if value is None:
        del values[name]
    else:
        values[name] = value
    result = _run_settings(isolated_project, values)
    assert result.returncode != 0
    assert f"Missing required setting: {name}" in result.stderr
    assert "private-token" not in result.stderr


@pytest.mark.parametrize(
    ("value", "expected"),
    [("true", True), ("TRUE", True), ("false", False), ("yes", False), ("1", False)],
    ids=["true", "uppercase", "false", "yes", "one"],
)
def test_debug_value(isolated_project: Path, value: str, expected: bool) -> None:
    """Only case-insensitive 'true' enables debug mode."""
    values = {
        "FFLOGS_TOKEN": "test-token",
        "DB_URI": "/tmp/reports.db",
        "BLOB_URI": "/tmp/blobs",
        "DASH_DEBUG": value,
    }
    result = _run_settings(isolated_project, values, f"import isolated.settings as s; assert s.DEBUG is {expected}")
    assert result.returncode == 0, result.stderr


def test_root_dotenv_and_environment_precedence(isolated_project: Path) -> None:
    """Load root .env from another cwd, preserving absolute paths and environment overrides."""
    database = isolated_project / "reports.db"
    blobs = isolated_project / "blobs"
    (isolated_project / ".env").write_text(
        f"FFLOGS_TOKEN=file-token\nDB_URI={database}\nBLOB_URI={blobs}\nDASH_DEBUG=true\n",
        encoding="utf-8",
    )
    code = (
        "from pathlib import Path; import isolated.settings as s; "
        "assert s.FFLOGS_TOKEN == 'environment-token'; "
        f"assert s.DB_URI == Path({str(database)!r}); "
        f"assert s.BLOB_URI == Path({str(blobs)!r}); "
        "assert s.DEBUG is True"
    )
    result = _run_settings(isolated_project, {"FFLOGS_TOKEN": "environment-token"}, code)
    assert result.returncode == 0, result.stderr
