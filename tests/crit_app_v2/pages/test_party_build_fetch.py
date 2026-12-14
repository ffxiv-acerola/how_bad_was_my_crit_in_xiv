"""Tests for party build-fetch callback orchestration."""

from types import SimpleNamespace
from unittest.mock import patch

import dash
import pytest

from crit_app_v2.build_providers.models import RoleBuildStatsModel, ValidatedRoleBuild
from crit_app_v2.build_providers.party_builds import (
    PartyBuildIssue,
    PartyBuildIssueKind,
    PartyBuildResults,
    PartyBuildSuccess,
)
from crit_app_v2.fflogs_encounters.encounter_preparation import EncounterPreparationError
from crit_app_v2.game_data import Role

with patch("dash.register_page"):
    from crit_app_v2.pages import party_analysis


def test_fetch_requires_click():
    """Do not start a fetch before a user clicks the button."""
    assert (
        party_analysis.fetch_gearsets(
            n_clicks=None, rows=[], encounter_data={}, raw_url="url", stat_ids=[], previous=None
        )
        == (dash.no_update,) * 4
    )


@pytest.mark.parametrize("unavailable", [False, True], ids=["changed", "unavailable"])
def test_fetch_rejects_untrusted_encounter(monkeypatch, unavailable):
    """Do not fetch builds when the encounter cannot be reloaded safely."""

    def fail(*_args):
        raise EncounterPreparationError(unavailable=unavailable)

    monkeypatch.setattr(party_analysis, "prepare_encounter", fail)
    monkeypatch.setattr(party_analysis, "fetch_party_builds", lambda *_: pytest.fail("Unexpected build fetch"))
    result = party_analysis.fetch_gearsets(
        n_clicks=1, rows=[], encounter_data={}, raw_url="url", stat_ids=[], previous=None
    )
    assert result[0] == []
    assert "resubmit" in result[2]
    assert result[3] is False


def test_fetch_rejects_malformed_grid_rows(monkeypatch):
    """Report a malformed grid without attempting provider requests."""
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    monkeypatch.setattr(party_analysis, "fetch_party_builds", lambda *_: pytest.fail("Unexpected build fetch"))
    result = party_analysis.fetch_gearsets(
        n_clicks=1, rows=[None], encounter_data={}, raw_url="url", stat_ids=[], previous=None
    )
    assert result[0] == []
    assert "unavailable" in result[2]
    assert result[3] is False


def test_fetch_applies_success_by_player_and_keeps_failed_fields(monkeypatch):
    """Map successful values by player ID while preserving other stats and references."""
    stats = RoleBuildStatsModel(
        main_stat=4000,
        determination=1000,
        speed_stat=500,
        critical_hit=2000,
        direct_hit=1000,
        weapon_damage=100,
        tenacity=None,
    )
    success = PartyBuildSuccess(
        12, "url", ValidatedRoleBuild(role=Role.MELEE, stats=stats), {"build_provider": "etro"}, None
    )
    issue = PartyBuildIssue(13, "Other", "bad", PartyBuildIssueKind.ROLE_MISMATCH)
    monkeypatch.setattr(party_analysis, "prepare_encounter", lambda *_: object())
    monkeypatch.setattr(party_analysis, "fetch_party_builds", lambda *_: PartyBuildResults((success,), (issue,)))
    ids = [{"player_id": 13, "stat": "critical_hit"}, {"player_id": 12, "stat": "critical_hit"}]
    previous = {"encounter": {"fight": 1}, "players": {"13": {"url": "old"}}}
    values, references, warning, hidden = party_analysis.fetch_gearsets(
        n_clicks=1, rows=[], encounter_data={"fight": 1}, raw_url="url", stat_ids=ids, previous=previous
    )
    assert values == [dash.no_update, 2000]
    assert references["players"]["13"] == {"url": "old"}
    assert references["players"]["12"]["url"] == "url"
    assert "Other" in warning
    assert hidden is False


def test_stat_feedback_maps_to_its_player_and_field(monkeypatch):
    """Pass explicit stat keys to the draft validator and map its feedback back."""
    from crit_app_v2.game_data import Role, Stats

    player = SimpleNamespace(player_id=12, role=Role.MELEE)
    monkeypatch.setattr(party_analysis.Encounter, "model_validate", lambda _: SimpleNamespace(players=[player]))
    monkeypatch.setattr(
        party_analysis,
        "validate_job_stats_form",
        lambda role, stats: SimpleNamespace(
            errors={stat: "bad" if stat is Stats.CRITICAL_HIT else None for stat in stats}
        ),
    )
    ids = [{"player_id": 12, "stat": "main_stat"}, {"player_id": 12, "stat": "critical_hit"}]
    assert party_analysis.validate_party_stats(values=[4000, 1], ids=ids, encounter_data={"x": 1}) == [None, "bad"]
    assert party_analysis.validate_party_stats(
        values=[4000, 1], ids=[ids[0], {**ids[1], "player_id": 13}], encounter_data={"x": 1}
    ) == [dash.no_update, dash.no_update]
