"""Tests for private dashboard error queries and synchronization."""

import sqlite3
from contextlib import closing

import pytest

from crit_app_v2.db.error_dashboard import (
    ErrorScope,
    ErrorSyncConflict,
    StatusChange,
    synchronize_errors,
)


def _change(scope: ErrorScope, timestamp: str, original: bool, active: bool) -> StatusChange:
    """Construct an update for a dashboard fixture row."""
    return StatusChange(
        scope=scope,
        error_id="same-id",
        error_ts=timestamp,
        original_active=original,
        active=active,
    )


def test_sync_queries_and_updates_both_scopes(dashboard_errors):
    """Sync resolves player errors and reopens party errors even with matching IDs."""
    initial = synchronize_errors([])
    assert [(row.scope, row.error_active, row.phase, row.error_week) for row in initial] == [
        (ErrorScope.PLAYER, True, 2, "2026-11-23"),
        (ErrorScope.PARTY, False, 1, "2026-11-23"),
    ]

    updated = synchronize_errors(
        [
            _change(ErrorScope.PLAYER, "2026-11-25T10:00:00", True, False),
            _change(ErrorScope.PARTY, "2026-11-24T10:00:00", False, True),
        ]
    )
    assert [(row.scope, row.error_active) for row in updated] == [(ErrorScope.PLAYER, False), (ErrorScope.PARTY, True)]
    assert updated[1].secondary_stat is None


@pytest.mark.parametrize(
    "concurrent_action", ["status", "replacement", "deletion"], ids=["status", "replacement", "deletion"]
)
def test_sync_conflict_rolls_back_all_changes(dashboard_errors, concurrent_action):
    """A concurrently changed or removed row rolls back every pending edit."""
    with closing(sqlite3.connect(dashboard_errors)) as connection, connection:
        if concurrent_action == "status":
            connection.execute("UPDATE error_party_analysis SET error_active = 1")
        elif concurrent_action == "replacement":
            connection.execute("UPDATE error_party_analysis SET error_ts = '2026-11-26T10:00:00'")
        else:
            connection.execute("DELETE FROM error_party_analysis")

    with pytest.raises(ErrorSyncConflict):
        synchronize_errors(
            [
                _change(ErrorScope.PLAYER, "2026-11-25T10:00:00", True, False),
                _change(ErrorScope.PARTY, "2026-11-24T10:00:00", False, True),
            ]
        )
    assert next(row for row in synchronize_errors([]) if row.scope == ErrorScope.PLAYER).error_active


def test_empty_dashboard(app_database):
    """An empty database returns no dashboard rows."""
    assert synchronize_errors([]) == []
