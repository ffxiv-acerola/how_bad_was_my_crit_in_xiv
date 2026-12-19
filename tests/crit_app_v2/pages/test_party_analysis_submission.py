"""Tests for party submission, background progress, and result navigation."""

import sqlite3
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import dash
import pytest

from crit_app_v2.analysis_history import AnalysisScope, HistoryRecord, history_from_storage
from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.game_data import Job
from crit_app_v2.party_analysis.workflow import PartyRunOutcome
from crit_app_v2.ui.fflogs_errors import fflogs_error_message

with patch("dash.register_page"):
    from crit_app_v2.pages import party_analysis


@pytest.fixture
def prepared(monkeypatch):
    """Stub the validated inputs for a one-player submission adapter test."""
    player = SimpleNamespace(job=Job.WARRIOR, player_name="Test player", player_id=1)
    party = SimpleNamespace(players=[SimpleNamespace(player=player)])
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: party)
    return party


@pytest.fixture
def submit():
    """Call the background callback with explicit browser state and capture progress."""
    updates = []

    def call(**overrides):
        arguments = {
            "set_progress": updates.append,
            "request": {"request_id": "request-id", "rebuild_id": None},
            "encounter": {"fight_id_resolved": 7},
            "fflogs_url": "log",
            "phase": "0",
            "stat_ids": [],
            "stats": [],
            "statuses": ["Ready"],
        }
        return party_analysis.analyze_party(**(arguments | overrides))

    return call, updates


def test_request_party_run_only_starts_on_submission_or_rebuild():
    """Normal page loads do not spawn background jobs; flagged saved pages do."""
    with pytest.raises(dash.exceptions.PreventUpdate):
        party_analysis.request_party_run(n_clicks=None, rebuild_id=None)
    assert party_analysis.request_party_run(n_clicks=None, rebuild_id="saved")["rebuild_id"] == "saved"
    assert party_analysis.request_party_run(n_clicks=1, rebuild_id="saved")["rebuild_id"] is None


@pytest.mark.parametrize(
    "statuses",
    [[], ["Incomplete", "Ready"], ["Ready", "Needs attention"]],
    ids=["empty", "incomplete", "invalid"],
)
def test_party_analysis_requires_all_builds_ready(statuses, submit, monkeypatch):
    """Reject incomplete builds before starting the calculation."""
    call, updates = submit
    monkeypatch.setattr(party_analysis, "run_serial_party_analysis", lambda *_: pytest.fail("Unexpected run"))
    feedback, result = call(statuses=statuses)
    assert feedback == "Complete all player builds before analyzing the party."
    assert result is None and not updates


def test_invalid_player_does_not_trigger_run(submit, monkeypatch):
    """Reject invalid player inputs before executing the analysis."""
    from crit_app_v2.party_analysis.preparation.party import PartyPreparationError, PartyPreparationErrorCode

    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())

    def fail(*_args):
        raise PartyPreparationError(PartyPreparationErrorCode.PLAYER, 2)

    monkeypatch.setattr(party_analysis, "prepare_party_analysis", fail)
    monkeypatch.setattr(party_analysis, "run_serial_party_analysis", lambda *_: pytest.fail("Unexpected run"))
    call, updates = submit
    feedback, result = call()
    assert "invalid" in feedback
    assert result is None and not updates


def test_malformed_payload_is_translated_without_running(submit, monkeypatch):
    """Render the preparation error for a malformed stat payload."""
    from crit_app_v2.party_analysis.preparation.party import PartyPreparationError, PartyPreparationErrorCode

    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())

    def fail(_encounter, _phase, stat_ids, _stats):
        assert stat_ids is None
        raise PartyPreparationError(PartyPreparationErrorCode.PAYLOAD)

    monkeypatch.setattr(party_analysis, "prepare_party_analysis", fail)
    call, _ = submit
    feedback, result = call(stat_ids=None)
    assert feedback == "The party builds are unavailable. Reload the encounter and try again."
    assert result is None


def test_encounter_database_failure_shows_safe_feedback(submit, monkeypatch):
    """Stop before preparation if the trusted encounter database is unavailable."""

    def fail(*_args):
        raise sqlite3.OperationalError("private detail")

    monkeypatch.setattr(party_analysis, "prepare_encounter", fail)
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: pytest.fail("Unexpected preparation"))
    call, _ = submit
    feedback, result = call()
    assert "unavailable" in feedback and "private detail" not in feedback
    assert result is None


def test_submission_publishes_progress_and_completion(prepared, submit, monkeypatch):
    """Publish progress through Dash and return the canonical completed analysis."""

    def run(party, progress, *, run_id, saved_analysis_id):
        assert party is prepared and saved_analysis_id is None
        progress(0, "Analyzing", 1)
        return PartyRunOutcome("saved", 0.5, 4, False)

    monkeypatch.setattr(party_analysis, "run_serial_party_analysis", run)
    call, updates = submit
    feedback, result = call()
    assert feedback == ""
    _, icons, percent, status = updates[0]
    assert status == "Analyzing" and percent == 0
    assert icons[0].children.bg == "teal.9"
    assert result["jobs"] == [("war", "Warrior", "Test player", 1)]
    assert result["analysis_id"] == "saved" and result["completed"] == 1
    assert result["active_player_id"] is None


def test_saved_rebuild_uses_trusted_saved_inputs(prepared, submit, monkeypatch):
    """A saved party rebuild ignores the draft and retains its canonical ID."""
    monkeypatch.setattr(party_analysis, "load_saved_party_analysis", lambda _: SimpleNamespace(prepared=prepared))
    monkeypatch.setattr(
        party_analysis, "prepare_party_analysis", lambda *_: pytest.fail("Unexpected draft preparation")
    )

    def run(party, progress, *, run_id, saved_analysis_id):
        assert party is prepared and saved_analysis_id == "saved"
        return PartyRunOutcome("saved", 0.5, 4, True)

    monkeypatch.setattr(party_analysis, "run_serial_party_analysis", run)
    call, _ = submit
    feedback, result = call(request={"rebuild_id": "saved"}, statuses=[])
    assert feedback == "" and result["analysis_id"] == "saved"


@pytest.mark.parametrize("kind", ["database", "fflogs"], ids=["database", "provider"])
def test_failed_run_reports_safe_feedback(prepared, submit, monkeypatch, kind):
    """Report safe errors without a completion ID or private exception details."""
    error = FFLogsError(FFLogsErrorCategory.FFLOGS_UNAVAILABLE, status_code=429, detail="private detail")

    def fail(*args, **kwargs):
        if kind == "fflogs":
            raise error
        raise sqlite3.OperationalError("private detail")

    monkeypatch.setattr(party_analysis, "run_serial_party_analysis", fail)
    call, _ = submit
    _, result = call()
    assert "private detail" not in result["status"]
    assert "analysis_id" not in result
    if kind == "fflogs":
        assert result["status"] == fflogs_error_message(error)
    else:
        assert "Party analysis failed" in result["status"]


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
    ("completed", "percent", "player_id"),
    [(0, 0, 11), (1, 50, 12), (2, 100, None)],
    ids=["first-player", "same-job-second-player", "complete"],
)
def test_party_progress_advances_by_player(completed, percent, player_id):
    """Highlight the actual active player when two players share a job."""
    encounter = {"fight_id_resolved": 7}
    state = {
        "encounter": encounter,
        "jobs": [("war", "Warrior", "First", 11), ("war", "Warrior", "Second", 12)],
        "completed": completed,
        "status": "Analyzing" if player_id else "Complete",
        "active_player_id": player_id,
    }
    _, icons, progress, status = party_analysis.show_party_progress(state=state, encounter=encounter)
    assert progress == percent and status == state["status"]
    assert [i for i, icon in enumerate(icons) if icon.children.bg == "teal.9"] == ([completed] if player_id else [])


def test_failed_party_run_does_not_close_inputs():
    """Leave the input panel open when a run fails."""
    encounter = {"fight_id_resolved": 7}
    with pytest.raises(dash.exceptions.PreventUpdate):
        party_analysis.open_completed_party(
            run_data={"encounter": encounter, "run_id": "run-id"}, encounter=encounter, pathname="/party_analysis/saved"
        )


def test_completed_party_is_recorded_once_across_navigation_and_recompute(monkeypatch):
    """A successful new run enters history and a same-ID rerun preserves its date."""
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
    run_data = {"encounter": encounter, "analysis_id": "saved"}
    path, _, _, history = party_analysis.open_completed_party(
        run_data=run_data, encounter=encounter, pathname="/party_analysis"
    )
    assert path == "/party_analysis/saved"
    assert history_from_storage(history).records == (first,)

    updated = first.model_copy(update={"analysis_datetime": datetime(2026, 4, 10), "percentile": 0.7})
    monkeypatch.setattr(party_analysis, "build_party_history_record", lambda *_: updated)
    monkeypatch.setattr(party_analysis, "party_result_card", lambda _: "results")
    _, card, panel, history = party_analysis.open_completed_party(
        run_data=run_data, encounter=encounter, pathname=path, history_data=history
    )
    assert card == "results" and panel is None
    assert history_from_storage(history).records == (first.model_copy(update={"percentile": 0.7}),)
