"""Tests for server-side validation and failure handling in the analysis submit callback."""

from unittest.mock import patch

import dash
import pytest
from dash.exceptions import PreventUpdate
from pydantic import AnyHttpUrl

from crit_app_v2.fflogs_encounters.models import (
    Encounter,
    EncounterPlayer,
    EncounterUrl,
)
from crit_app_v2.game_data import Job, Role
from crit_app_v2.ui.fflogs_encounter import encounter_to_store

with patch("dash.register_page"):
    from crit_app_v2.pages import analysis

REPORT = "abcdefghijklmnop"
URL = f"https://www.fflogs.com/reports/{REPORT}?fight=7"
RESUBMIT = "Please resubmit the FFLogs URL; the encounter changed."
UNAVAILABLE = "Please resubmit the FFLogs URL; the encounter is unavailable."
BAD_PLAYER = "Please select a player in the selected role."
BAD_PHASE = "Select a valid fight phase."


def _encounter(url: str = URL, encounter_id: int = 93, last_phase_index: int | None = 0) -> Encounter:
    """Build an encounter with one Tank (id 12) and one Healer (id 13)."""
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl(url)),
        fight_id_resolved=7,
        encounter_id=encounter_id,
        encounter_name="Black Cat",
        last_phase_index=last_phase_index,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[
            EncounterPlayer(
                player_name="Tank", player_server="S", player_id=12, pet_ids=[], job=Job.WARRIOR, role=Role.TANK
            ),
            EncounterPlayer(
                player_name="Healer", player_server="S", player_id=13, pet_ids=[], job=Job.WHITE_MAGE, role=Role.HEALER
            ),
        ],
        limit_break=None,
    )


def _submit(**overrides):
    """Call the submit callback with a valid Warrior draft, overriding any argument."""
    args = {
        "n_clicks": 1,
        "selected_role": Role.TANK.value,
        "main_stat_pre_bonus": 4000,
        "determination": 1500,
        "speed_stat": 400,
        "critical_hit": 2000,
        "direct_hit": 1000,
        "weapon_damage": 100,
        "tenacity": 500,
        "encounter_data": encounter_to_store(_encounter()),
        "raw_fflogs_url": URL,
        "selected_phase": "0",
        "selected_player_id": "12",
    }
    args.update(overrides)
    return analysis.analyze_and_register_rotation(**args)


@pytest.fixture
def stored_encounter(monkeypatch):
    """Serve the trusted encounter from the database layer."""
    encounter = _encounter()
    monkeypatch.setattr(
        "crit_app_v2.fflogs_encounters.encounter_preparation.load_encounter", lambda _report, _fight: encounter
    )
    return encounter


@pytest.fixture
def no_prior_work(monkeypatch):
    """Fail the test if a rejected submission reaches the prior-analysis search."""

    def unexpected(*_args):
        pytest.fail("A rejected submission must not search for or run an analysis.")

    monkeypatch.setattr(analysis, "search_prior_player_analyses", unexpected)


def test_unclicked_button_prevents_update():
    """Do nothing before the button has been clicked."""
    with pytest.raises(PreventUpdate):
        _submit(n_clicks=None)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"selected_player_id": None}, "No player selected."),
        ({"encounter_data": None}, "Please submit an FFLogs URL and select a player."),
        ({"raw_fflogs_url": "  "}, "Please submit an FFLogs URL and select a player."),
        ({"encounter_data": {"not": "an encounter"}}, RESUBMIT),
        ({"raw_fflogs_url": "https://example.com/reports/abc?fight=7"}, RESUBMIT),
        ({"raw_fflogs_url": "https://www.fflogs.com/reports/zzzzzzzzzzzzzzzz?fight=7"}, RESUBMIT),
        ({"raw_fflogs_url": f"https://www.fflogs.com/reports/{REPORT}?fight=8"}, RESUBMIT),
        (
            {"encounter_data": encounter_to_store(_encounter(f"https://www.fflogs.com/reports/{REPORT}?fight=last"))},
            RESUBMIT,
        ),
    ],
    ids=[
        "no-player",
        "no-encounter",
        "blank-url",
        "invalid-encounter",
        "bad-url",
        "other-report",
        "other-fight",
        "last",
    ],
)
def test_stale_or_missing_client_state_is_rejected(overrides, message, stored_encounter, no_prior_work):
    """Reject missing or stale browser state before touching the database."""
    assert _submit(**overrides) == (dash.no_update, message, dash.no_update)


@pytest.mark.parametrize("failure", [None, ValueError("bad rows")], ids=["missing", "invalid-rows"])
def test_unavailable_server_encounter_is_rejected(monkeypatch, no_prior_work, failure, caplog):
    """Reject when the trusted encounter is absent or cannot be loaded."""

    def load(_report, _fight):
        if failure is not None:
            raise failure
        return None

    monkeypatch.setattr("crit_app_v2.fflogs_encounters.encounter_preparation.load_encounter", load)

    assert _submit() == (dash.no_update, UNAVAILABLE, dash.no_update)
    if failure is not None:
        assert "bad rows" in caplog.text
    else:
        assert not caplog.records


def test_unsupported_encounter_is_rejected(monkeypatch, no_prior_work):
    """Reject encounters that are not player-analyzeable."""
    monkeypatch.setattr(
        "crit_app_v2.fflogs_encounters.encounter_preparation.load_encounter", lambda _r, _f: _encounter(encounter_id=-1)
    )

    assert _submit() == (dash.no_update, UNAVAILABLE, dash.no_update)


@pytest.mark.parametrize(
    "overrides",
    [
        {"selected_player_id": "abc"},
        {"selected_player_id": "99"},
        {"selected_role": Role.HEALER.value},
        {"selected_role": "Bard"},
    ],
    ids=["non-int-id", "unknown-player", "wrong-role", "unknown-role"],
)
def test_player_must_exist_in_the_trusted_roster_with_that_role(overrides, stored_encounter, no_prior_work):
    """Validate the selected player and role against the server's encounter, not the browser."""
    assert _submit(**overrides) == (dash.no_update, BAD_PLAYER, dash.no_update)


@pytest.mark.parametrize("phase", ["abc", "-1"], ids=["non-int", "negative"])
def test_malformed_phase_is_rejected(phase, stored_encounter, no_prior_work):
    """Reject phases that are not non-negative integers."""
    assert _submit(selected_phase=phase) == (dash.no_update, BAD_PHASE, dash.no_update)


def test_phase_not_offered_for_the_encounter_is_rejected(monkeypatch, no_prior_work):
    """Reject a phase when the encounter has no unreached-phase information to clamp it."""
    monkeypatch.setattr(
        "crit_app_v2.fflogs_encounters.encounter_preparation.load_encounter",
        lambda _r, _f: _encounter(last_phase_index=None),
    )

    assert _submit(selected_phase="3") == (dash.no_update, BAD_PHASE, dash.no_update)


def test_phase_beyond_the_last_reached_phase_is_clamped(monkeypatch, stored_encounter):
    """Clamp a requested phase to the last phase reached instead of rejecting it."""
    searches = []
    monkeypatch.setattr(analysis, "search_prior_player_analyses", lambda *a: searches.append(a) or ("prior", False))

    assert _submit(selected_phase="5") == ("/analysis/prior", "", dash.no_update)
    assert searches[0][2] == 0


def test_reused_analysis_searches_by_matching_build_reference(monkeypatch, stored_encounter):
    """Include the external build and selected set when checking for reuse."""
    searches = []
    monkeypatch.setattr(
        analysis, "search_prior_player_analyses", lambda *args: searches.append(args) or ("prior", False)
    )
    loaded = {
        "build_provider": "xivgear.app",
        "build_url": {"build_url": "https://xivgear.app/?page=bis%7Ctest"},
        "build_index": None,
        "build_role": "Tank",
        "sets": [
            {
                "response_index": 2,
                "build_name": "Build",
                "build_stats": {
                    "main_stat": 4000,
                    "determination": 1500,
                    "speed_stat": 400,
                    "critical_hit": 2000,
                    "direct_hit": 1000,
                    "weapon_damage": 100,
                    "tenacity": 500,
                },
            }
        ],
    }
    assert _submit(loaded_build=loaded, selected_build_index="2") == ("/analysis/prior", "", dash.no_update)
    assert searches[0][-4:] == ("xivgear.app", "https://xivgear.app/?page=bis%7Ctest", None, 2)


def test_reused_analysis_search_omits_invalid_build(monkeypatch, stored_encounter):
    """Treat stale or invalid loaded-build state as a manual submission."""
    searches = []
    monkeypatch.setattr(
        analysis, "search_prior_player_analyses", lambda *args: searches.append(args) or ("prior", False)
    )
    assert _submit(loaded_build={"build_provider": "xivgear.app"}, selected_build_index="2")[0] == "/analysis/prior"
    assert searches[0][-4:] == (None, None, None, None)


def test_saved_analysis_reuses_its_persisted_build_reference(monkeypatch, stored_encounter):
    """Use the server's saved reference when resubmitting an unchanged saved build."""
    from types import SimpleNamespace

    record = SimpleNamespace(
        report_id=REPORT,
        fight_id=7,
        phase_id=0,
        player_id=12,
        job="Warrior",
        main_stat_pre_bonus=4000,
        secondary_stat_pre_bonus=500,
        determination=1500,
        speed=400,
        critical_hit=2000,
        direct_hit=1000,
        weapon_damage=100,
        delay=3.36,
        job_build_provider="xivgear.app",
        job_build_url="https://xivgear.app/?page=sheet",
        job_build_id=None,
        job_build_index=2,
    )
    monkeypatch.setattr(analysis, "load_player_analysis_record", lambda _: record, raising=False)
    searches = []
    monkeypatch.setattr(
        analysis, "search_prior_player_analyses", lambda *args: searches.append(args) or ("prior", False)
    )
    assert _submit(saved_analysis_id="prior")[0] == "/analysis/prior"
    assert searches[0][-4:] == ("xivgear.app", "https://xivgear.app/?page=sheet", None, 2)


def test_saved_healer_reference_ignores_legacy_strength(monkeypatch, stored_encounter):
    """Preserve a saved provider reference when the old row contains Strength."""
    from types import SimpleNamespace

    record = SimpleNamespace(
        report_id=REPORT,
        fight_id=7,
        phase_id=0,
        player_id=13,
        job="WhiteMage",
        main_stat_pre_bonus=4000,
        secondary_stat_pre_bonus=214,
        determination=1500,
        speed=400,
        critical_hit=2000,
        direct_hit=1000,
        weapon_damage=100,
        delay=3.44,
        job_build_provider="xivgear.app",
        job_build_url="https://xivgear.app/?page=sheet",
        job_build_id=None,
        job_build_index=2,
    )
    monkeypatch.setattr(analysis, "load_player_analysis_record", lambda _: record)
    searches = []
    monkeypatch.setattr(
        analysis, "search_prior_player_analyses", lambda *args: searches.append(args) or ("prior", False)
    )
    _submit(saved_analysis_id="prior", selected_role=Role.HEALER.value, selected_player_id="13")
    assert searches[0][-4:] == ("xivgear.app", "https://xivgear.app/?page=sheet", None, 2)


@pytest.mark.parametrize(
    "change", ["stats", "player", "loaded-build"], ids=["edited-stats", "different-player", "loaded-internal-build"]
)
def test_saved_reference_requires_matching_server_record(monkeypatch, stored_encounter, change):
    """Do not reuse a saved reference after changing inputs or selecting another build."""
    from types import SimpleNamespace

    record = SimpleNamespace(
        report_id=REPORT,
        fight_id=7,
        phase_id=0,
        player_id=12,
        job="Warrior",
        main_stat_pre_bonus=4000,
        secondary_stat_pre_bonus=500,
        determination=1500,
        speed=400,
        critical_hit=2000,
        direct_hit=1000,
        weapon_damage=100,
        delay=3.36,
        job_build_provider="xivgear.app",
        job_build_url="https://xivgear.app/?page=sheet",
        job_build_id=None,
        job_build_index=2,
    )
    if change == "player":
        record.player_id = 13
    monkeypatch.setattr(analysis, "load_player_analysis_record", lambda _: record)
    searches = []
    monkeypatch.setattr(
        analysis, "search_prior_player_analyses", lambda *args: searches.append(args) or ("prior", False)
    )
    overrides = {"saved_analysis_id": "prior"}
    if change == "stats":
        overrides["critical_hit"] = 2001
    elif change == "loaded-build":
        overrides["loaded_build"] = {"build_provider": "internal"}
    _submit(**overrides)
    assert searches[0][-4:] == (None, None, None, None)


def test_invalid_stats_are_rejected(stored_encounter, no_prior_work):
    """Reject stats that fail strict model validation."""
    message = "The selected role and job stats are invalid. Review the build."

    assert _submit(main_stat_pre_bonus=None) == (dash.no_update, message, dash.no_update)
    assert _submit(tenacity=None) == (dash.no_update, message, dash.no_update)


def test_stale_tenacity_is_dropped_for_non_tanks(monkeypatch, stored_encounter):
    """Ignore a hidden Tenacity value when the selected role is not a Tank."""
    searches = []

    def search(*args):
        searches.append(args)
        return "prior-id", False

    monkeypatch.setattr(analysis, "search_prior_player_analyses", search)

    result = _submit(selected_role=Role.HEALER.value, selected_player_id="13", tenacity=500)

    assert result == ("/analysis/prior-id", "", dash.no_update)
    assert searches[0][6] != 500


@pytest.fixture
def new_analysis(monkeypatch, stored_encounter):
    """Make the submission reach the rotation step with no prior analysis."""
    monkeypatch.setattr(analysis, "search_prior_player_analyses", lambda *_args: (None, False))


def test_rotation_failure_is_logged_and_reported(monkeypatch, new_analysis):
    """Write an error row and show the failure when the analysis raises."""
    logged = []

    def fail(_prepared):
        raise RuntimeError("fflogs exploded")

    monkeypatch.setattr(analysis, "calculate_player_analysis", fail)
    monkeypatch.setattr(analysis, "insert_error_player_analysis", logged.append)

    assert _submit() == (
        dash.no_update,
        "There was an issue performing the analysis. This issue has been logged and will be addressed.",
        dash.no_update,
    )
    assert len(logged) == 1
    assert (logged[0].player_id, logged[0].error_message, logged[0].job) == (12, "fflogs exploded", "Warrior")


def test_error_logging_failure_does_not_claim_it_was_logged(monkeypatch, new_analysis, caplog):
    """Report a logging failure without exposing the internal errors."""

    def fail(_prepared):
        raise RuntimeError("fflogs exploded")

    def fail_logging(_record):
        raise OSError("db locked")

    monkeypatch.setattr(analysis, "calculate_player_analysis", fail)
    monkeypatch.setattr(analysis, "insert_error_player_analysis", fail_logging)

    assert _submit() == (
        dash.no_update,
        "There was an issue performing the analysis. We couldn't log the issue; please try again later.",
        dash.no_update,
    )
    assert "fflogs exploded" in caplog.text
    assert "db locked" in caplog.text
