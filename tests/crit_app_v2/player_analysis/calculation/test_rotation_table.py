"""Tests for building rotation tables from prepared player analyses."""

from types import SimpleNamespace

import pytest

from crit_app_v2.game_data import Job, Role
from crit_app_v2.game_data.encounters import ENCOUNTER_PHASES
from crit_app_v2.player_analysis.calculation import rotation_table
from crit_app_v2.player_analysis.calculation.rotation_table import build_rotation_table
from crit_app_v2.player_analysis.preparation.models import PlayerAnalysisInput


@pytest.fixture
def captured(monkeypatch):
    """Replace ``RotationTable`` with a recorder returning a configurable result."""
    calls = []
    state = SimpleNamespace(rotation_df=object())

    def fake_table(*args):
        calls.append(args)
        return SimpleNamespace(rotation_df=state.rotation_df)

    monkeypatch.setattr(rotation_table, "RotationTable", fake_table)
    monkeypatch.setattr(rotation_table, "fflogs_headers", lambda: {"Authorization": "Bearer test"})
    return SimpleNamespace(calls=calls, state=state)


def test_player_encounter_and_stats_are_passed_to_the_rotation_table(captured, make_prepared):
    """Send the FFLogs identifiers, job, player and stats in the order the table expects."""
    prepared = make_prepared(Role.TANK, Job.WARRIOR)

    result = build_rotation_table(prepared)

    args = captured.calls[0]
    stats = prepared.player_input.stats
    assert args[0] == {"Authorization": "Bearer test"}
    assert args[1:12] == (
        "abcdefghijklmnop",
        2,
        "Warrior",
        21,
        stats.critical_hit,
        stats.direct_hit,
        stats.determination,
        stats.main_stat,
        stats.weapon_damage,
        100,
        0,
    )
    assert args[-4:] == ({}, (), (), stats.tenacity)
    assert result.rotation_df is captured.state.rotation_df


def test_phase_names_are_numbered_from_one_for_phased_encounters(captured, make_prepared):
    """Map phase indexes starting at 1 to the encounter's phase names."""
    prepared = make_prepared(Role.TANK, Job.WARRIOR)
    phased_id = next(iter(ENCOUNTER_PHASES))
    prepared.encounter.__dict__["encounter_id"] = phased_id

    build_rotation_table(prepared)

    phases = captured.calls[0][-4]
    assert phases == dict(enumerate(ENCOUNTER_PHASES[phased_id].phase_names, start=1))


def test_missing_rotation_actions_raise(captured, make_prepared):
    """Raise when no actions were found for the selected phase."""
    captured.state.rotation_df = None

    with pytest.raises(ValueError, match="No rotation actions"):
        build_rotation_table(make_prepared(Role.TANK, Job.WARRIOR))


@pytest.mark.parametrize(
    ("pet_ids", "excluded_ids"),
    [(None, None), ((10, 11), (20, 21))],
    ids=["no-ids", "populated-ids"],
)
def test_rotation_receives_normalized_encounter_ids(captured, make_prepared, pet_ids, excluded_ids):
    """Pass absent or populated immutable encounter IDs into rotation analysis."""
    prepared = make_prepared(Role.TANK, Job.WARRIOR)
    player = prepared.player_input.player.model_copy(update={"pet_ids": pet_ids})
    encounter = prepared.encounter.model_copy(update={"players": (player,), "excluded_enemy_ids": excluded_ids})
    prepared = prepared.model_copy(
        update={
            "encounter": encounter,
            "player_input": PlayerAnalysisInput(player=player, stats=prepared.player_input.stats),
        }
    )

    build_rotation_table(prepared)

    assert captured.calls[0][-3:-1] == (pet_ids, excluded_ids)
