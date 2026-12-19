"""Tests for the initial party-analysis readiness check."""

import sqlite3
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import dash
import pytest

from crit_app_v2.analysis_history import AnalysisScope, HistoryRecord, history_from_storage
from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.game_data import Job
from crit_app_v2.party_analysis.runs import PartyRunProgress
from crit_app_v2.party_analysis.workflow import PartyRunOutcome
from crit_app_v2.ui.fflogs_errors import fflogs_error_message

with patch("dash.register_page"):
    from crit_app_v2.pages import party_analysis


@pytest.mark.parametrize(
    ("clicks", "statuses", "expected"),
    [
        (None, ["Ready"], dash.no_update),
        (1, [], "Complete all player builds before analyzing the party."),
        (1, ["Incomplete", "Ready"], "Complete all player builds before analyzing the party."),
        (1, ["Ready", "Needs attention"], "Complete all player builds before analyzing the party."),
        (1, ["Ready", "Ready"], ""),
    ],
    ids=["unclicked", "empty", "incomplete", "invalid", "all-ready"],
)
def test_party_analysis_requires_all_builds_ready(clicks, statuses, expected, monkeypatch):
    """Gate the placeholder analysis on a nonempty list of Ready statuses."""
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    player = SimpleNamespace(job=Job.WARRIOR, player_name="Test player", player_id=1)
    prepared = SimpleNamespace(players=[SimpleNamespace(player=player)])
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: prepared)
    monkeypatch.setattr(
        party_analysis,
        "find_prior_party_analyses",
        lambda _: SimpleNamespace(party_analysis_id="saved", needs_recompute=False, players={}),
    )
    monkeypatch.setattr(party_analysis, "DEBUG", False)
    monkeypatch.setattr(party_analysis, "start_party_run", lambda *_: "run-id")
    result, preview, ticks, max_ticks = party_analysis.analyze_party(
        n_clicks=clicks,
        encounter={"draft": "unchanged"},
        fflogs_url="log",
        phase="0",
        stat_ids=[],
        stats=[],
        status_ids=[],
        statuses=statuses,
    )
    assert result == expected
    if expected == "":
        assert preview["jobs"] == [("war", "Warrior", "Test player", 1)]
        assert preview["run_id"] == "run-id"
        assert (ticks, max_ticks) == (0, -1)
    else:
        assert preview is ticks is max_ticks is dash.no_update


def test_invalid_player_does_not_trigger_lookup(monkeypatch):
    """Reject an invalid player before searching for previous analyses."""
    from crit_app_v2.party_analysis.preparation import PartyPreparationError, PartyPreparationErrorCode

    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())

    def fail(*_args):
        raise PartyPreparationError(PartyPreparationErrorCode.PLAYER, 2)

    monkeypatch.setattr(party_analysis, "prepare_party_analysis", fail)
    monkeypatch.setattr(party_analysis, "find_prior_party_analyses", lambda _: pytest.fail("Lookup must not run"))
    result, *_ = party_analysis.analyze_party(
        n_clicks=1, encounter={}, fflogs_url="log", phase="0", stat_ids=[], stats=[], status_ids=[], statuses=["Ready"]
    )
    assert "invalid" in result


def test_malformed_payload_is_translated_without_lookup(monkeypatch):
    """Render the preparation error for a malformed stat payload."""
    from crit_app_v2.party_analysis.preparation import PartyPreparationError, PartyPreparationErrorCode

    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())

    def fail(_encounter, _phase, stat_ids, stats):
        assert stat_ids is None
        raise PartyPreparationError(PartyPreparationErrorCode.PAYLOAD)

    monkeypatch.setattr(party_analysis, "prepare_party_analysis", fail)
    monkeypatch.setattr(party_analysis, "find_prior_party_analyses", lambda _: pytest.fail("Unexpected lookup"))
    result, *_ = party_analysis.analyze_party(
        n_clicks=1,
        encounter={},
        fflogs_url="log",
        phase="0",
        stat_ids=None,
        stats=[],
        status_ids=[],
        statuses=["Ready"],
    )
    assert result == "The party builds are unavailable. Reload the encounter and try again."


def test_prior_lookup_failure_shows_safe_feedback(monkeypatch):
    """Hide database details if prior analysis lookup fails."""
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: object())

    def fail(_party):
        raise sqlite3.OperationalError("private detail")

    monkeypatch.setattr(party_analysis, "find_prior_party_analyses", fail)
    result, *_ = party_analysis.analyze_party(
        n_clicks=1, encounter={}, fflogs_url="log", phase="0", stat_ids=[], stats=[], status_ids=[], statuses=["Ready"]
    )
    assert "unavailable" in result
    assert "private detail" not in result


def test_encounter_database_failure_shows_safe_feedback(monkeypatch):
    """Stop before preparation if the trusted encounter database is unavailable."""

    def fail(*_args):
        raise sqlite3.OperationalError("private detail")

    monkeypatch.setattr(party_analysis, "prepare_encounter", fail)
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: pytest.fail("Unexpected preparation"))
    result, *_ = party_analysis.analyze_party(
        n_clicks=1, encounter={}, fflogs_url="log", phase="0", stat_ids=[], stats=[], status_ids=[], statuses=["Ready"]
    )
    assert "unavailable" in result
    assert "private detail" not in result


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], "0 of 0 builds ready"),
        (["Incomplete", "Ready", "Needs attention"], "1 of 3 builds ready"),
        (["Ready", "Ready"], "2 of 2 builds ready"),
    ],
    ids=["empty", "partial", "complete"],
)
def test_party_build_readiness_counts_ready_statuses(statuses, expected):
    """Count Ready badges without treating other statuses as ready."""
    assert party_analysis.party_build_readiness(statuses=statuses) == expected


@pytest.mark.parametrize(
    ("tick", "percent", "label", "running"),
    [
        (0, 0, "Analyzing 1 of 2 · Warrior · First", True),
        (1, 50, "Analyzing 2 of 2 · Warrior · Second", True),
        (2, 100, "Analysis complete (50.0% party percentile). ID: saved", False),
    ],
    ids=["first-player", "same-job-second-player", "complete"],
)
def test_party_progress_advances_by_player(tick, percent, label, running, monkeypatch):
    """Render the actual server progress for players who share a job."""
    encounter = {"fight_id_resolved": 7}
    preview = {
        "encounter": encounter,
        "jobs": [("war", "Warrior", "First", 11), ("war", "Warrior", "Second", 12)],
        "run_id": "run-id",
    }
    state = PartyRunProgress(
        tick,
        label,
        11 + tick if running else None,
        not running,
        None if running else PartyRunOutcome("saved", 0.5, 4, False),
    )
    monkeypatch.setattr(party_analysis, "get_party_run", lambda _: state)
    _, icons, progress, status, disabled, timer_disabled, locked = party_analysis.show_party_progress(
        run_data=preview, ticks=tick, encounter=encounter
    )
    assert progress == percent
    assert status == label
    assert disabled is running
    assert timer_disabled is not running
    assert locked is running
    assert [index for index, icon in enumerate(icons) if icon.children.bg == "teal.9"] == ([tick] if running else [])


def test_debug_submission_uses_normal_prior_lookup_and_progress(monkeypatch):
    """Debug mode follows the same prepared analysis workflow as production."""
    player = SimpleNamespace(job=Job.WARRIOR, player_name="Test player", player_id=1)
    prepared = SimpleNamespace(players=[SimpleNamespace(player=player)])

    def lookup(received):
        assert received is prepared
        calls.append(received)

    calls = []

    monkeypatch.setattr(party_analysis, "DEBUG", True)
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: prepared)
    monkeypatch.setattr(party_analysis, "find_prior_party_analyses", lookup)
    monkeypatch.setattr(party_analysis, "start_party_run", lambda *_: "run-id")
    feedback, progress, ticks, max_ticks = party_analysis.analyze_party(
        n_clicks=1,
        encounter={"loaded": True},
        fflogs_url="log",
        phase="0",
        stat_ids=[],
        stats=[],
        status_ids=[],
        statuses=["Ready"],
    )
    assert feedback == ""
    assert calls == [prepared]
    assert progress == {
        "encounter": {"loaded": True},
        "jobs": [("war", "Warrior", "Test player", 1)],
        "run_id": "run-id",
    }
    assert (ticks, max_ticks) == (0, -1)


def test_party_progress_renders_safe_fflogs_failure(monkeypatch):
    """Display the shared safe provider message and stop polling on failure."""
    error = FFLogsError(FFLogsErrorCategory.FFLOGS_UNAVAILABLE, status_code=429, detail="internal response")
    state = PartyRunProgress(done=True, fflogs_error=error)
    monkeypatch.setattr(party_analysis, "get_party_run", lambda _: state)
    encounter = {"fight_id_resolved": 7}
    run = {"encounter": encounter, "run_id": "run-id", "jobs": [("war", "Warrior", "First", 11)]}
    _, _, _, status, disabled, timer_disabled, locked = party_analysis.show_party_progress(run, 1, encounter)
    assert status == fflogs_error_message(error)
    assert "internal response" not in status
    assert not disabled and timer_disabled
    assert not locked


def test_failed_party_run_does_not_close_inputs(monkeypatch):
    """Leave the input panel open when a run fails."""
    monkeypatch.setattr(party_analysis, "get_party_run", lambda _: PartyRunProgress(done=True))
    encounter = {"fight_id_resolved": 7}
    with pytest.raises(dash.exceptions.PreventUpdate):
        party_analysis.open_completed_party(
            disabled=True,
            run_data={"encounter": encounter, "run_id": "run-id"},
            encounter=encounter,
            pathname="/party_analysis/saved",
        )


def test_completed_party_is_recorded_once_across_navigation_and_recompute(monkeypatch):
    """A successful new run enters history and a same-ID rerun preserves its date."""
    outcome = PartyRunOutcome("saved", 0.5, 4, False)
    monkeypatch.setattr(party_analysis, "get_party_run", lambda _: PartyRunProgress(done=True, outcome=outcome))
    saved = SimpleNamespace(result=object())
    monkeypatch.setattr(party_analysis, "load_saved_party_analysis", lambda _: saved)
    first = HistoryRecord(
        analysis_id="saved",
        scope=AnalysisScope.PARTY,
        analysis_datetime=datetime(2025, 4, 10),
        log_datetime=datetime(2025, 4, 9),
        encounter_short_name="m1s",
        kill_time=100,
        job="",
        player_name="",
        percentile=0.5,
        party_size=8,
    )
    monkeypatch.setattr(party_analysis, "build_party_history_record", lambda *_: first)
    encounter = {"fight_id_resolved": 7}
    run_data = {"encounter": encounter, "run_id": "run-id"}
    path, _, _, history = party_analysis.open_completed_party(
        disabled=True, run_data=run_data, encounter=encounter, pathname="/party_analysis"
    )
    assert path == "/party_analysis/saved"
    assert history_from_storage(history).records == (first,)

    updated = first.model_copy(update={"analysis_datetime": datetime(2026, 4, 10), "percentile": 0.7})
    monkeypatch.setattr(party_analysis, "build_party_history_record", lambda *_: updated)
    monkeypatch.setattr(party_analysis, "party_result_card", lambda _: "results")
    _, card, panel, history = party_analysis.open_completed_party(
        disabled=True,
        run_data=run_data,
        encounter=encounter,
        pathname=path,
        history_data=history,
    )
    assert card == "results" and panel is None
    assert history_from_storage(history).records == (first.model_copy(update={"percentile": 0.7}),)
