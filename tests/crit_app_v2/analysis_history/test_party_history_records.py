"""Test recording completed parties and reading their linked player summaries."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from crit_app_v2.analysis_history import AnalysisScope, party_records
from crit_app_v2.game_data import Job
from crit_app_v2.party_analysis.persistence.prior_analyses import PriorPartyAnalyses, PriorPlayerAnalysis


@pytest.fixture
def saved_party():
    """Build a persisted party context with duplicate jobs and distinct player IDs."""
    players = tuple(
        SimpleNamespace(player=SimpleNamespace(player_id=pid, job=Job.NINJA, player_name=f"Player {pid}"))
        for pid in range(4)
    )
    prepared = SimpleNamespace(players=players, encounter=SimpleNamespace(encounter_id=97), phase_id=2)
    prior = PriorPartyAnalyses({pid: PriorPlayerAnalysis(f"member-{pid}", False) for pid in range(4)}, "party", False)
    return SimpleNamespace(prepared=prepared, prior=prior, result=SimpleNamespace(fight_duration=65.5, percentile=0.75))


def test_completed_party_history_record(saved_party, monkeypatch):
    """Use the saved result, actual fight timestamp and member count."""
    logged = datetime(2025, 4, 9, 20, 0)
    analyzed = datetime(2025, 4, 10, 11, 0)

    def load_rotation(analysis_id):
        assert analysis_id == "member-0"
        return SimpleNamespace(fight_start_time=logged.timestamp() * 1000)

    monkeypatch.setattr(party_records, "load_rotation_blob", load_rotation)
    record = party_records.build_party_history_record(saved_party, analyzed)
    assert (record.analysis_id, record.scope, record.party_size) == ("party", AnalysisScope.PARTY, 4)
    assert (record.log_datetime, record.analysis_datetime) == (logged, analyzed)
    assert (record.encounter_short_name, record.kill_time, record.percentile) == ("m5s p2", 65.5, 0.75)


def test_incomplete_party_cannot_be_recorded(saved_party):
    """Do not record an analysis before a result is available."""
    saved_party.result = None
    with pytest.raises(ValueError):
        party_records.build_party_history_record(saved_party, datetime.now())


def test_party_member_history_uses_linked_player_ids(saved_party, monkeypatch):
    """Return each member and its saved percentile, even with duplicate jobs."""
    monkeypatch.setattr(party_records, "load_saved_party_analysis", lambda _: saved_party)
    monkeypatch.setattr(party_records, "load_rotation_blob", lambda analysis_id: analysis_id)
    monkeypatch.setattr(party_records, "load_distribution_blob", lambda _: object())
    monkeypatch.setattr(party_records, "observed_rotation_result", lambda rotation, _: (0, int(rotation[-1]) / 10))
    members = party_records.load_party_history_members("party")
    assert [member.analysis_id for member in members] == [f"member-{pid}" for pid in range(4)]
    assert [member.percentile for member in members] == [0, 0.1, 0.2, 0.3]


def test_party_member_history_skips_obsolete_blobs(saved_party, monkeypatch):
    """Legacy parties awaiting a rebuild still have links and no stale percentiles."""
    saved_party.result = None
    monkeypatch.setattr(party_records, "load_saved_party_analysis", lambda _: saved_party)
    monkeypatch.setattr(party_records, "load_rotation_blob", lambda _: pytest.fail("Unexpected blob load"))
    members = party_records.load_party_history_members("party")
    assert len(members) == 4
    assert all(member.percentile is None for member in members)


def test_unknown_party_returns_no_members(monkeypatch):
    """An unknown saved party is distinguishable from one with a roster."""
    monkeypatch.setattr(party_records, "load_saved_party_analysis", lambda _: None)
    assert party_records.load_party_history_members("missing") is None


def test_missing_member_analysis_id_is_rejected(saved_party, monkeypatch):
    """Reject a party with an absent saved member rather than creating a broken link."""
    saved_party.prior.players[0] = PriorPlayerAnalysis(None, False)
    monkeypatch.setattr(party_records, "load_saved_party_analysis", lambda _: saved_party)
    with pytest.raises(ValueError):
        party_records.build_party_history_record(saved_party, datetime.now())
    with pytest.raises(ValueError):
        party_records.load_party_history_members("party")


def test_unavailable_member_result_preserves_roster(saved_party, monkeypatch):
    """An unavailable player blob leaves only that player's percentile empty."""
    monkeypatch.setattr(party_records, "load_saved_party_analysis", lambda _: saved_party)
    monkeypatch.setattr(party_records, "load_rotation_blob", lambda analysis_id: analysis_id)

    def load_distribution(analysis_id):
        if analysis_id == "member-1":
            raise FileNotFoundError(analysis_id)
        return object()

    monkeypatch.setattr(party_records, "load_distribution_blob", load_distribution)
    monkeypatch.setattr(party_records, "observed_rotation_result", lambda *_: (0, 0.5))
    members = party_records.load_party_history_members("party")
    assert [member.percentile for member in members] == [0.5, None, 0.5, 0.5]
