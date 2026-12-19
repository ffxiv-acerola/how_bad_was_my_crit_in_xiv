"""Tests for the analysis-history page and grid rows."""

from datetime import datetime
from unittest.mock import patch

import pytest
from dash.exceptions import PreventUpdate

from crit_app_v2.analysis_history import (
    AnalysisScope,
    HistoryLibrary,
    HistoryRecord,
    history_to_storage,
)
from crit_app_v2.analysis_history.party_records import PartyHistoryMember
from crit_app_v2.game_data import Job

with patch("dash.register_page"):
    from crit_app_v2.pages import analysis_history

populate_history_grid = analysis_history.populate_history_grid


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


def test_party_and_standalone_analyses_are_listed():
    """Both party roots and independent player results appear, but legacy children are nested."""
    party = _record("party", scope=AnalysisScope.PARTY, party_size=8)
    player = _record("player")

    rows = populate_history_grid(
        history_to_storage(HistoryLibrary(records=(party, player))),
        [
            _legacy("legacy-party", analysis_scope="Party Analysis", hierarchy="Parent"),
            _legacy("player", analysis_scope="Party Analysis", hierarchy="Child", hierarchy_id="legacy-party"),
        ],
    )

    assert [row["link"] for row in rows] == [
        "[Party analysis](/party_analysis/legacy-party)",
        "[Party analysis](/party_analysis/party)",
        "[Player analysis](/analysis/player)",
    ]
    assert rows[1]["player"] == "8 players"
    assert rows[1]["party"] is True


def test_expanding_party_loads_members_on_demand(monkeypatch):
    """Expand a legacy party using its actual linked member results."""
    legacy = [_legacy("party", analysis_scope="Party Analysis")]

    def members(analysis_id):
        assert analysis_id == "party"
        return (PartyHistoryMember("a", "Character", Job.NINJA, 0.42),)

    monkeypatch.setattr(analysis_history, "load_party_history_members", members)
    event = {"colId": "player", "rowId": "party:party", "value": True}
    row = analysis_history.toggle_party_history(event, None, legacy)["update"][0]
    assert row["expanded"] is True
    assert row["members"][0]["href"] == "/analysis/a"
    assert row["members"][0]["percentile"] == 0.42
    event["value"] = False
    monkeypatch.setattr(analysis_history, "load_party_history_members", lambda _: pytest.fail("Unexpected lookup"))
    row = analysis_history.toggle_party_history(event, None, legacy)["update"][0]
    assert not row["expanded"]
    assert "members" not in row


def test_unknown_party_member_lookup_has_safe_feedback(monkeypatch):
    """Show an unavailable-party message without losing the history row."""
    legacy = [_legacy("party", analysis_scope="Party Analysis")]
    monkeypatch.setattr(analysis_history, "load_party_history_members", lambda _: None)
    event = {"colId": "player", "rowId": "party:party", "value": True}
    row = analysis_history.toggle_party_history(event, None, legacy)["update"][0]
    assert row["memberError"]


def test_expanding_unlisted_party_does_not_load_members(monkeypatch):
    """Ignore expansion events for rows absent from browser history."""
    monkeypatch.setattr(analysis_history, "load_party_history_members", lambda _: pytest.fail("Unexpected lookup"))
    with pytest.raises(PreventUpdate):
        analysis_history.toggle_party_history({"colId": "player", "rowId": "party:missing", "value": True}, None, None)


def test_missing_or_corrupt_stores_show_an_empty_grid():
    """Absent or invalid browser data never raises."""
    assert populate_history_grid(None, None) == []
    assert populate_history_grid("garbage", {"a": 1}) == []
