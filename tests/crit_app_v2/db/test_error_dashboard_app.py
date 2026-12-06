"""Tests for the isolated error dashboard's authentication and callback."""

import importlib
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from copy import deepcopy

import pytest
from dash import no_update
from dash.exceptions import PreventUpdate

from crit_app_v2.db.error_dashboard import synchronize_errors
from crit_app_v2.db.errors import insert_error_party_analysis
from crit_app_v2.ui.error_dashboard import error_chart


@pytest.fixture
def dashboard(monkeypatch):
    """Load the separate app with test-only credentials."""
    monkeypatch.setenv("ERROR_DASHBOARD_USERNAME", "dashboard-test")
    monkeypatch.setenv("ERROR_DASHBOARD_PASSWORD", "test-password")
    monkeypatch.setenv("DASH_AUTH_SECRET", "test-secret")
    return importlib.import_module("crit_app_v2.errors_app")


def test_dashboard_requires_authentication(monkeypatch):
    """The dashboard, layout, and callback endpoint require credentials."""
    monkeypatch.setenv("ERROR_DASHBOARD_USERNAME", "dashboard-test")
    monkeypatch.setenv("ERROR_DASHBOARD_PASSWORD", "test-password")
    monkeypatch.setenv("DASH_AUTH_SECRET", "test-secret")
    code = """
import base64
from crit_app_v2.errors_app import error_server
client = error_server.test_client()
credentials = base64.b64encode(b'dashboard-test:test-password').decode()
for path in ('/errors/', '/errors/_dash-layout', '/errors/_dash-dependencies'):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={'Authorization': f'Basic {credentials}'}).status_code == 200
assert client.post('/errors/_dash-update-component', json={}).status_code == 401
"""
    result = subprocess.run([sys.executable, "-c", code], env=os.environ.copy(), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "setting",
    ["ERROR_DASHBOARD_USERNAME", "ERROR_DASHBOARD_PASSWORD", "DASH_AUTH_SECRET"],
    ids=["username", "password", "secret"],
)
def test_dashboard_rejects_missing_auth_settings(monkeypatch, setting):
    """The private server refuses to start without each authentication setting."""
    monkeypatch.setenv("ERROR_DASHBOARD_USERNAME", "dashboard-test")
    monkeypatch.setenv("ERROR_DASHBOARD_PASSWORD", "test-password")
    monkeypatch.setenv("DASH_AUTH_SECRET", "test-secret")
    monkeypatch.delenv(setting)
    result = subprocess.run(
        [sys.executable, "-c", "import crit_app_v2.errors_app"],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert f"Missing required setting: {setting}" in result.stderr
    assert "test-password" not in result.stderr


def test_callback_syncs_only_edited_rows_and_pulls_new_errors(dashboard, dashboard_errors):
    """Sync preserves concurrent changes to untouched rows and refreshes the grid."""
    rows, snapshot, _, _, _, _ = dashboard.sync_dashboard(None, [], None)
    snapshot = deepcopy(snapshot)
    rows[0]["resolved"] = True
    with closing(sqlite3.connect(dashboard_errors)) as connection, connection:
        connection.execute("UPDATE error_party_analysis SET error_active = 1")
    insert_error_party_analysis(
        "new-report",
        8,
        0,
        93,
        ["Warrior"],
        ["New Player"],
        [3],
        [4000],
        [500],
        [1500],
        [400],
        [2000],
        [1000],
        [100],
        [1.0],
        0,
        [""],
        "new",
        "traceback",
    )

    refreshed, new_snapshot, chart, _, _, hidden = dashboard.sync_dashboard(1, rows, snapshot)
    assert {(row["scope"], row["player_name"], row["resolved"]) for row in refreshed} == {
        ("Player", "Player", True),
        ("Party", "Other", False),
        ("Party", "New Player", False),
    }
    assert len(new_snapshot) == len(refreshed)
    counts = {trace.name: sum(trace.y) for trace in chart.data}
    assert counts == {"Outstanding": 2, "Resolved": 1}
    assert hidden is False


def test_callback_preserves_edits_on_conflict(dashboard, dashboard_errors):
    """Conflicting edits are retained with an explicit error message."""
    rows, snapshot, _, _, _, _ = dashboard.sync_dashboard(None, [], None)
    snapshot = deepcopy(snapshot)
    rows[0]["resolved"] = True
    with closing(sqlite3.connect(dashboard_errors)) as connection, connection:
        connection.execute("UPDATE error_player_analysis SET error_ts = '2026-11-26T10:00:00'")
    grid, saved, chart, message, color, hidden = dashboard.sync_dashboard(1, rows, snapshot)
    assert grid is no_update and saved is no_update and chart is no_update
    assert "changed or was removed" in message
    assert color == "red" and hidden is False


def test_callback_reports_database_failure_and_can_retry(dashboard, monkeypatch, app_database):
    """A failed initial load reports an error and the sync button can retry."""
    real_sync = dashboard.synchronize_errors

    def fail(_changes):
        """Simulate an unavailable database."""
        raise sqlite3.OperationalError("private database detail")

    monkeypatch.setattr(dashboard, "synchronize_errors", fail)
    result = dashboard.sync_dashboard(None, [], None)
    assert result[0] is no_update
    assert "private database detail" not in result[3]
    monkeypatch.setattr(dashboard, "synchronize_errors", real_sync)
    result = dashboard.sync_dashboard(1, [], None)
    assert result[0] == [] and result[1] == []


def test_callback_rejects_incomplete_grid(dashboard, dashboard_errors):
    """Missing or duplicated grid rows cannot silently discard pending edits."""
    rows, snapshot, _, _, _, _ = dashboard.sync_dashboard(None, [], None)
    result = dashboard.sync_dashboard(1, rows[:1], snapshot)
    assert result[0] is no_update and result[1] is no_update
    assert result[4] == "red"


def test_error_chart_groups_weekly_counts_by_status(dashboard_errors):
    """Stack outstanding and resolved errors by week, excluding undated errors."""
    player, party = synchronize_errors([])
    errors = [
        player,
        party,
        player.model_copy(update={"error_week": "2026-11-30"}),
        player.model_copy(update={"error_week": None}),
    ]
    figure = error_chart(errors)
    traces = {trace.name: trace for trace in figure.data}
    assert figure.layout.barmode == "stack"
    assert set(traces) == {"Outstanding", "Resolved"}
    assert list(traces["Outstanding"].x) == ["2026-11-23", "2026-11-30"]
    assert list(traces["Outstanding"].y) == [1, 1]
    assert list(traces["Resolved"].x) == ["2026-11-23", "2026-11-30"]
    assert list(traces["Resolved"].y) == [1, 0]


@pytest.mark.parametrize(
    ("field", "title"),
    [("error_message", "Error"), ("traceback", "Traceback")],
    ids=["error", "traceback"],
)
def test_error_detail_opens_with_exact_copyable_text(dashboard, field, title):
    """Open the selected cell with whitespace intact for viewing and copying."""
    text = "first line\n  indented line\n\nlast line"
    assert dashboard.show_error_detail({"colId": field, "value": text}) == (True, title, text, text)


@pytest.mark.parametrize(
    "clicked",
    [None, {"colId": "resolved", "value": True}, {"colId": "traceback", "value": None}],
    ids=["no-click", "other-cell", "invalid-value"],
)
def test_error_detail_ignores_other_clicks(dashboard, clicked):
    """Only error and traceback text cells open the detail modal."""
    with pytest.raises(PreventUpdate):
        dashboard.show_error_detail(clicked)
