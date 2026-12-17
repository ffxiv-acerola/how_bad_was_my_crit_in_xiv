"""Tests for the initial party-analysis readiness check."""

import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import dash
import pytest

with patch("dash.register_page"):
    from crit_app_v2.pages import party_analysis


@pytest.mark.parametrize(
    ("clicks", "statuses", "expected"),
    [
        (None, ["Ready"], dash.no_update),
        (1, [], "Complete all player builds before analyzing the party."),
        (1, ["Incomplete", "Ready"], "Complete all player builds before analyzing the party."),
        (1, ["Ready", "Needs attention"], "Complete all player builds before analyzing the party."),
        (1, ["Ready", "Ready"], "Party analysis is not available yet."),
    ],
    ids=["unclicked", "empty", "incomplete", "invalid", "all-ready"],
)
def test_party_analysis_requires_all_builds_ready(clicks, statuses, expected, monkeypatch):
    """Gate the placeholder analysis on a nonempty list of Ready statuses."""
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: object())
    monkeypatch.setattr(
        party_analysis,
        "find_prior_party_analyses",
        lambda _: SimpleNamespace(party_analysis_id="saved", needs_recompute=False, players={}),
    )
    monkeypatch.setattr(
        party_analysis, "load_limit_break_hits", lambda *_: pytest.fail("Saved result needs no LB query")
    )
    result = party_analysis.analyze_party(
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


def test_invalid_player_does_not_trigger_lookup(monkeypatch):
    """Reject an invalid player before searching for previous analyses."""
    from crit_app_v2.party_analysis.preparation import PartyPreparationError, PartyPreparationErrorCode

    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())

    def fail(*_args):
        raise PartyPreparationError(PartyPreparationErrorCode.PLAYER, 2)

    monkeypatch.setattr(party_analysis, "prepare_party_analysis", fail)
    monkeypatch.setattr(party_analysis, "find_prior_party_analyses", lambda _: pytest.fail("Lookup must not run"))
    result = party_analysis.analyze_party(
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
    result = party_analysis.analyze_party(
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
    result = party_analysis.analyze_party(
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
    result = party_analysis.analyze_party(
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


def test_limit_break_failure_after_preparation_and_lookup(monkeypatch):
    """Load LB for a party that needs computation and show safe failure feedback."""
    from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
    from crit_app_v2.party_analysis.prior_analyses import PriorPartyAnalyses

    trusted = object()
    prepared = SimpleNamespace(encounter=trusted, phase_id=2)
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: trusted)
    monkeypatch.setattr(party_analysis, "prepare_party_analysis", lambda *_: prepared)
    calls = []

    def lookup(party):
        assert party is prepared
        calls.append("lookup")
        return PriorPartyAnalyses({}, None, False)

    error = FFLogsError(FFLogsErrorCategory.UNEXPECTED_RESPONSE, detail="private detail")

    def load(encounter, phase_id):
        assert encounter is trusted
        assert phase_id == 2
        calls.append("limit break")
        raise error

    monkeypatch.setattr(party_analysis, "find_prior_party_analyses", lookup)
    monkeypatch.setattr(party_analysis, "load_limit_break_hits", load)
    result = party_analysis.analyze_party(
        n_clicks=1, encounter={}, fflogs_url="log", phase="2", stat_ids=[], stats=[], status_ids=[], statuses=["Ready"]
    )
    assert calls == ["lookup", "limit break"]
    assert result == party_analysis.fflogs_error_message(error)
