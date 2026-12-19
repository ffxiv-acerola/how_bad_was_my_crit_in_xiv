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
    for name in (
        "FFLOGS_TOKEN",
        "DB_URI",
        "BLOB_URI",
        "DASH_DEBUG",
        "DASH_CACHE_DIR",
        "REACT_VERSION",
        "PYTHON_DOTENV_DISABLED",
    ):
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


@pytest.mark.parametrize("use_custom_path", [False, True], ids=["default", "configured"])
def test_background_cache_path(isolated_project: Path, use_custom_path: bool) -> None:
    """Share the callback cache beside the database unless a path is configured."""
    database = isolated_project / "data" / "reports.db"
    expected = isolated_project / "job-cache" if use_custom_path else database.parent / "dash-cache"
    values = {
        "FFLOGS_TOKEN": "test-token",
        "DB_URI": str(database),
        "BLOB_URI": str(isolated_project / "blobs"),
        "DASH_DEBUG": "false",
    }
    if use_custom_path:
        values["DASH_CACHE_DIR"] = str(expected)
    result = _run_settings(
        isolated_project,
        values,
        f"from pathlib import Path; import isolated.settings as s; assert s.DASH_CACHE_DIR == Path({str(expected)!r})",
    )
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


@pytest.mark.parametrize(
    ("react_version", "expected"),
    [(None, "19.2.4"), ("18.3.1", "18.3.1")],
    ids=["default", "configured"],
)
def test_react_version_setting(isolated_project: Path, react_version: str | None, expected: str) -> None:
    """Keep the current React version by default and honor an explicit version."""
    values = {
        "FFLOGS_TOKEN": "test-token",
        "DB_URI": "/tmp/reports.db",
        "BLOB_URI": "/tmp/blobs",
        "DASH_DEBUG": "false",
    }
    if react_version is not None:
        values["REACT_VERSION"] = react_version
    result = _run_settings(
        isolated_project, values, f"import isolated.settings as s; assert s.REACT_VERSION == {expected!r}"
    )
    assert result.returncode == 0, result.stderr


def test_blank_react_version_is_rejected(isolated_project: Path) -> None:
    """Reject an explicitly blank React version instead of silently defaulting."""
    values = {
        "FFLOGS_TOKEN": "test-token",
        "DB_URI": "/tmp/reports.db",
        "BLOB_URI": "/tmp/blobs",
        "DASH_DEBUG": "false",
        "REACT_VERSION": " ",
    }
    result = _run_settings(isolated_project, values)
    assert result.returncode != 0
    assert "Missing required setting: REACT_VERSION" in result.stderr


@pytest.mark.parametrize(
    "module",
    ["crit_app_v2.app", "crit_app_v2.errors_app"],
    ids=["public-app", "error-dashboard"],
)
def test_apps_use_configured_react_version(monkeypatch: pytest.MonkeyPatch, module: str) -> None:
    """Both Dash entry points pass the configured version to the renderer."""
    monkeypatch.setenv("REACT_VERSION", "18.3.1")
    monkeypatch.setenv("ERROR_DASHBOARD_USERNAME", "dashboard-test")
    monkeypatch.setenv("ERROR_DASHBOARD_PASSWORD", "test-password")
    monkeypatch.setenv("DASH_AUTH_SECRET", "test-secret")
    code = (
        "import dash._dash_renderer as renderer; "
        "versions = []; renderer._set_react_version = versions.append; "
        f"import {module}; assert versions == ['18.3.1']"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
