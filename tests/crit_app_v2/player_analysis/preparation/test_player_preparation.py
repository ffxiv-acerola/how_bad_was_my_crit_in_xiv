"""Tests for preparing submitted player analyses."""

import pytest

from crit_app_v2.game_data import Job, Role, Stats
from crit_app_v2.player_analysis.preparation.player import (
    PreparationError,
    PreparationErrorCode,
    prepare_player_analysis,
)


def _values(prepared):
    """Return submitted form values from a valid build."""
    return {stat: getattr(prepared.player_input.stats.build.stats, stat.value) for stat in Stats}


def test_prepare_player_derives_bonus_and_context(make_prepared):
    """Prepare trusted player and stats using the encounter's role bonus."""
    original = make_prepared(Role.TANK, Job.WARRIOR)
    result = prepare_player_analysis(original.encounter, 21, Role.TANK, 0, _values(original))
    assert result.player_input.player.player_id == 21
    assert result.player_input.stats.party_bonus == 1.01
    assert result.encounter_level == original.encounter_level


@pytest.mark.parametrize("phase", ["0", 0, None], ids=["string", "integer", "missing"])
def test_prepare_player_accepts_phase_inputs(make_prepared, phase):
    """Convert scalar phase values and default a missing selection to the whole fight."""
    original = make_prepared(Role.TANK, Job.WARRIOR)
    result = prepare_player_analysis(original.encounter, 21, Role.TANK, phase, _values(original))
    assert result.phase_id == 0


@pytest.mark.parametrize("phase", ["bad", ["0"]], ids=["non-numeric", "list"])
def test_prepare_player_rejects_malformed_phase(make_prepared, phase):
    """Classify invalid scalar values and multi-value selections as phase errors."""
    original = make_prepared(Role.TANK, Job.WARRIOR)
    with pytest.raises(PreparationError) as error:
        prepare_player_analysis(original.encounter, 21, Role.TANK, phase, _values(original))
    assert error.value.code is PreparationErrorCode.PHASE


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("missing-player", PreparationErrorCode.PLAYER),
        ("wrong-role", PreparationErrorCode.PLAYER),
        ("negative-phase", PreparationErrorCode.PHASE),
        ("invalid-phase", PreparationErrorCode.PHASE),
        ("invalid-build", PreparationErrorCode.BUILD),
        ("unsupported", PreparationErrorCode.ENCOUNTER),
    ],
    ids=["missing-player", "wrong-role", "negative-phase", "invalid-phase", "invalid-build", "unsupported"],
)
def test_prepare_player_classifies_invalid_inputs(make_prepared, case, expected):
    """Classify each rejected input without returning a prepared analysis."""
    original = make_prepared(Role.TANK, Job.WARRIOR)
    encounter = original.encounter
    player_id, role, phase = 21, Role.TANK, 0
    values = _values(original)
    if case == "missing-player":
        player_id = 99
    elif case == "wrong-role":
        role = Role.HEALER
    elif case == "negative-phase":
        phase = -1
    elif case == "invalid-phase":
        encounter = encounter.model_copy(update={"last_phase_index": None})
        phase = 1
    elif case == "invalid-build":
        values[Stats.MAIN_STAT] = 0
    else:
        encounter = encounter.model_copy(update={"encounter_id": -1})
    with pytest.raises(PreparationError) as error:
        prepare_player_analysis(encounter, player_id, role, phase, values)
    assert error.value.code is expected
