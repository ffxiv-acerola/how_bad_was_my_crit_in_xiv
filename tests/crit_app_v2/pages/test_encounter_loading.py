"""Tests for the FFLogs encounter-loading callback and role restriction."""

from unittest.mock import Mock, patch

import dash
import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPersonnel, EncounterUrl
from crit_app_v2.game_data import Job, Role
from crit_app_v2.ui.fflogs_encounter import encounter_to_store
from crit_app_v2.ui.fflogs_errors import fflogs_error_message

with patch("dash.register_page"):
    from crit_app_v2.pages import analysis


def _encounter(encounter_id: int = 93) -> Encounter:
    """Build a one-player encounter whose URL used ``fight=last``."""
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=last")),
        fight_id_resolved=7,
        encounter_id=encounter_id,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[
            EncounterPersonnel(
                player_name="Tank", player_server="S", player_id=12, pet_ids=[], job=Job.WARRIOR, role=Role.TANK
            )
        ],
        limit_break=None,
    )


@pytest.fixture
def saved(monkeypatch) -> list[Encounter]:
    """Record encounters passed to persistence."""
    saved: list[Encounter] = []
    monkeypatch.setattr(analysis, "save_encounter", saved.append)
    return saved


def test_unclicked_button_updates_nothing():
    """Leave every output unchanged before the first click."""
    assert analysis.load_encounter_from_url(None, "url", Role.TANK.value) == (dash.no_update,) * 8


@pytest.mark.parametrize("url", [None, "   "], ids=["none", "blank"])
def test_blank_url_prompts_for_input_and_clears_state(url, saved):
    """Ask for a URL and clear any loaded encounter."""
    result = analysis.load_encounter_from_url(1, url, Role.TANK.value)

    assert result[:3] == (None, "Enter an FFLogs report URL.", dash.no_update)
    assert saved == []


def test_fflogs_error_is_rendered_through_shared_adapter(monkeypatch, saved):
    """Show the shared message for a normalized FFLogs failure without persisting."""
    error = FFLogsError(FFLogsErrorCategory.REPORT_UNAVAILABLE)

    def fail(_url):
        raise error

    monkeypatch.setattr(analysis, "fetch_encounter", fail)

    result = analysis.load_encounter_from_url(1, "https://fflogs.example", Role.TANK.value)

    assert result[:2] == (None, fflogs_error_message(error))
    assert saved == []


def test_archived_report_error_reaches_encounter_feedback(monkeypatch, saved):
    """Show archived-report feedback for an FFLogs GraphQL error without saving."""
    response = Mock()
    response.json.return_value = {
        "errors": [
            {
                "message": "This report has been archived. Subscribing users can access the report content via the /user API endpoint."
            }
        ]
    }
    monkeypatch.setattr("crit_app_v2.fflogs_encounters.client.requests.post", Mock(return_value=response))

    result = analysis.load_encounter_from_url(
        1, "https://www.fflogs.com/reports/8qt9QmFYT7BwzHPD?fight=61", Role.TANK.value
    )

    assert result[:2] == (None, fflogs_error_message(FFLogsError(FFLogsErrorCategory.REPORT_ARCHIVED)))
    assert saved == []


def test_unsupported_encounter_is_not_persisted(monkeypatch, saved):
    """Report unsupported encounters and keep them out of the database."""
    monkeypatch.setattr(analysis, "fetch_encounter", lambda _url: _encounter(encounter_id=-1))

    result = analysis.load_encounter_from_url(1, "https://fflogs.example", Role.TANK.value)

    assert result[0] is None
    assert result[1]
    assert saved == []


def test_success_rewrites_url_to_the_resolved_fight(monkeypatch, saved):
    """Replace ``fight=last`` in the URL input with the resolved fight and persist once."""
    encounter = _encounter()
    monkeypatch.setattr(analysis, "fetch_encounter", lambda _url: encounter)

    result = analysis.load_encounter_from_url(1, "https://fflogs.example", Role.TANK.value)

    assert saved == [encounter]
    assert result[1] is None
    assert result[2] == str(encounter.encounter_url.build_url)


def test_role_change_without_a_loaded_encounter_updates_nothing():
    """Skip updating the player list when no encounter is loaded."""
    assert analysis.restrict_players_to_role(Role.TANK.value, None, None) is dash.no_update


def test_role_change_rebuilds_the_player_list():
    """Re-render the player list for the newly selected role."""
    result = analysis.restrict_players_to_role(Role.HEALER.value, encounter_to_store(_encounter()), "12")

    assert result.value is None
