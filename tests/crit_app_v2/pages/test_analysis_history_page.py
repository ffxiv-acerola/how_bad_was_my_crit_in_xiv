"""Tests for the analysis-history page and grid rows."""

from datetime import datetime
from unittest.mock import patch

from crit_app_v2.analysis_history import (
    AnalysisScope,
    Hierarchy,
    HistoryLibrary,
    HistoryRecord,
    history_to_storage,
)

with patch("dash.register_page"):
    from crit_app_v2.pages.analysis_history import populate_history_grid


def _record(analysis_id: str, minute: int = 0, **overrides) -> HistoryRecord:
    """Build a history record analyzed at a given minute."""
    values = {
        "analysis_id": analysis_id,
        "scope": AnalysisScope.PLAYER,
        "analysis_datetime": datetime(2025, 4, 10, 11, minute),
        "log_datetime": datetime(2025, 4, 9, 20, 0),
        "encounter_short_name": "m1s",
        "kill_time": 65.5,
        "job": "whm",
        "player_name": "Player",
        "percentile": 0.5,
    }
    values.update(overrides)
    return HistoryRecord(**values)


def _legacy(analysis_id: str, **overrides) -> dict:
    """Build a legacy store entry."""
    entry = {
        "analysis_id": analysis_id,
        "analysis_scope": "Player Analysis",
        "analysis_datetime": "2025-04-10T11:30:00.000000",
        "log_datetime": "2025-04-09T20:00:00.000000",
        "encounter_short_name": "p9s",
        "kill_time": "01:05.500",
        "job": "war",
        "player_name": "Legacy",
        "analysis_percentile": 0.25,
        "hierarchy": None,
        "hierarchy_id": None,
    }
    entry.update(overrides)
    return entry


def test_rows_show_v2_and_legacy_history_newest_first():
    """Both stores appear in one grid ordered by analysis time."""
    v2 = history_to_storage(HistoryLibrary(records=(_record("new", minute=45),)))

    rows = populate_history_grid(v2, [_legacy("old")])

    assert [row["player"] for row in rows] == ["Player", "Legacy"]
    assert rows[0]["link"] == "[Player analysis](/analysis/new)"
    assert rows[0]["killTime"] == "01:05.500"
    assert rows[0]["analysisDate"] == "2025-04-10 11:45"


def test_v2_record_wins_over_the_same_legacy_analysis():
    """An analysis present in both stores is listed once, from the v2 store."""
    v2 = history_to_storage(HistoryLibrary(records=(_record("same", player_name="V2"),)))

    rows = populate_history_grid(v2, [_legacy("same")])

    assert [row["player"] for row in rows] == ["V2"]


def test_party_analyses_are_hidden():
    """Party analyses are not listed until the party page exists."""
    party = _record("party", scope=AnalysisScope.PARTY, hierarchy=Hierarchy.PARENT)

    rows = populate_history_grid(
        history_to_storage(HistoryLibrary(records=(party,))),
        [_legacy("legacy-party", analysis_scope="Party Analysis", hierarchy="Parent")],
    )

    assert rows == []


def test_missing_or_corrupt_stores_show_an_empty_grid():
    """Absent or invalid browser data never raises."""
    assert populate_history_grid(None, None) == []
    assert populate_history_grid("garbage", {"a": 1}) == []
