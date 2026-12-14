"""Tests for the party encounter loading callback."""

from unittest.mock import patch

import dash
import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer, EncounterUrl
from crit_app_v2.game_data import Job, Role
from crit_app_v2.ui.fflogs_encounter import encounter_title, encounter_to_store, phase_select_state
from crit_app_v2.ui.fflogs_errors import fflogs_error_message

with patch("dash.register_page"):
    from crit_app_v2.pages import party_analysis


@pytest.fixture
def party_encounter():
    """Create a party with duplicate jobs and distinct player IDs."""
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=last")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[
            EncounterPlayer(
                player_name=name, player_server="S", player_id=player_id, pet_ids=[], job=Job.WARRIOR, role=Role.TANK
            )
            for name, player_id in [("First", 1), ("Second", 2)]
        ],
        limit_break=None,
    )


def test_unsubmitted_party_encounter_does_not_update():
    """Leave the form unchanged before submission."""
    assert party_analysis.load_party_encounter(None, "url") == (dash.no_update,) * 14


@pytest.mark.parametrize("url", [None, "  "], ids=["missing", "blank"])
def test_blank_party_url_clears_previous_encounter(url, monkeypatch):
    """Clear the old roster and ask for a URL when the input is blank."""
    monkeypatch.setattr(party_analysis, "fetch_encounter", lambda _: pytest.fail("Unexpected fetch"))
    result = party_analysis.load_party_encounter(1, url)
    assert result[:2] == (None, "Enter an FFLogs report URL.")
    assert result[3] == ""
    assert result[7:] == ([], {"display": "none"}, None, None, "", True, "")


def test_party_fflogs_error_clears_encounter(monkeypatch):
    """Render normalized FFLogs errors without saving an encounter."""
    error = FFLogsError(FFLogsErrorCategory.REPORT_UNAVAILABLE)

    def fail(_url):
        raise error

    monkeypatch.setattr(party_analysis, "fetch_encounter", fail)
    monkeypatch.setattr(party_analysis, "save_encounter", lambda _: pytest.fail("Unexpected save"))
    result = party_analysis.load_party_encounter(1, "url")
    assert result[:2] == (None, fflogs_error_message(error))
    assert result[7:] == ([], {"display": "none"}, None, None, "", True, "")


def test_party_unsupported_encounter_is_not_saved(monkeypatch, party_encounter):
    """Reject fights that are not eligible for party analysis."""
    monkeypatch.setattr(party_analysis, "fetch_encounter", lambda _: party_encounter)
    monkeypatch.setattr(party_analysis, "is_party_analyzeable", lambda _: False)
    monkeypatch.setattr(party_analysis, "save_encounter", lambda _: pytest.fail("Unexpected save"))
    result = party_analysis.load_party_encounter(1, "url")
    assert result[0] is None
    assert result[1]
    assert result[7:] == ([], {"display": "none"}, None, None, "", True, "")


def test_party_encounter_loads_and_saves_trusted_roster(monkeypatch, party_encounter):
    """Persist the resolved encounter and populate the phase and roster."""
    saved = []
    monkeypatch.setattr(party_analysis, "fetch_encounter", lambda _: party_encounter)
    monkeypatch.setattr(party_analysis, "save_encounter", saved.append)
    result = party_analysis.load_party_encounter(1, "url")
    assert saved == [party_encounter]
    assert result[:4] == (
        encounter_to_store(party_encounter),
        None,
        str(party_encounter.encounter_url.build_url),
        encounter_title(party_encounter),
    )
    assert result[4:7] == phase_select_state(party_encounter)
    assert [row["player_id"] for row in result[7]] == [1, 2]
    assert all(row["gearset_url"] == "" for row in result[7])
    assert result[8] == {"display": "block"}


def test_toggle_all_builds_uses_current_accordion_state(party_encounter):
    """Expand partially open builds and collapse only when all are open."""
    encounter_data = encounter_to_store(party_encounter)
    ids = [{"type": "party-role-accordion", "role": Role.TANK.value}]
    assert party_analysis.toggle_all_party_builds(
        n_clicks=1, accordion_ids=ids, current_values=[["1"]], encounter_data=encounter_data
    ) == [["1", "2"]]
    assert party_analysis.toggle_all_party_builds(
        n_clicks=2, accordion_ids=ids, current_values=[["1", "2"]], encounter_data=encounter_data
    ) == [[]]
    assert (
        party_analysis.party_build_toggle_label(
            current_values=[["1"]], encounter_data=encounter_data, accordion_ids=ids
        )
        == "Expand all"
    )
    assert (
        party_analysis.party_build_toggle_label(
            current_values=[["1", "2"]], encounter_data=encounter_data, accordion_ids=ids
        )
        == "Collapse all"
    )
    assert (
        party_analysis.toggle_all_party_builds(n_clicks=1, accordion_ids=ids, current_values=[[]], encounter_data=None)
        is dash.no_update
    )
