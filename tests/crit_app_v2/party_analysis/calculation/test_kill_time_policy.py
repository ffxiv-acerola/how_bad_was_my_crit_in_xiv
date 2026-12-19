"""Tests for whole-fight kill-time timing policy."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from crit_app_v2.fflogs_encounters.limit_break import LimitBreakHit
from crit_app_v2.fflogs_encounters.models import Encounter
from crit_app_v2.party_analysis.calculation import kill_time
from crit_app_v2.party_analysis.calculation.calculation_settings import party_calculation_settings
from crit_app_v2.party_analysis.calculation.dps_distribution import PartyDamageDistribution
from crit_app_v2.party_analysis.calculation.kill_time import resolve_kill_time_window
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis


def rotation(*, end=100_000, kill=True):
    """Build a minimal rotation with the given fight outcome and endpoint."""
    return SimpleNamespace(fight_end_time=end, fight_start_time=0, kill=kill)


def party(encounter_id=1079, phase_id=0):
    """Provide the prepared encounter and eligibility used by timing."""
    return PreparedPartyAnalysis.model_construct(
        encounter=Encounter.model_construct(encounter_id=encounter_id),
        phase_id=phase_id,
        encounter_level=100,
    )


def test_phase_analysis_does_not_require_rotations():
    """Phase results omit kill-time analysis without examining rotation data."""
    assert resolve_kill_time_window(party(1079, 2), ()) is None


@pytest.mark.parametrize("encounter_id", [100, 1079], ids=["ordinary", "fru"])
@pytest.mark.parametrize("kill", [True, False], ids=["kill", "wipe"])
def test_whole_fight_endpoint_policy(encounter_id, kill):
    """Only kills use the recorded whole-fight endpoint, including FRU."""
    window = resolve_kill_time_window(party(encounter_id), (rotation(kill=kill), rotation(kill=kill)))
    if kill:
        assert window is not None
        assert window.end_timestamp_ms == 100_000
        assert window.cutoff_timestamp_ms(2.5) == 97_500
    else:
        assert window is None


@pytest.mark.parametrize(
    "rotations",
    [(), (rotation(), rotation(end=99_000)), (rotation(kill=False), rotation()), (rotation(end=float("nan")),)],
    ids=["no-rotations", "inconsistent-end", "inconsistent-kill", "invalid-end"],
)
def test_invalid_timing_is_rejected(rotations):
    """Reject incompatible timing among full player rotations."""
    with pytest.raises(ValueError):
        resolve_kill_time_window(party(), rotations)


def test_kill_time_clippings_use_shared_cutoff_and_skip_empty_players(monkeypatch):
    """Clip each player using its prepared identity and subtract only LB after the cutoff."""
    prepared = party()
    player = SimpleNamespace(player_input=SimpleNamespace(player=SimpleNamespace(player_id=1)))
    monkeypatch.setattr(PreparedPartyAnalysis, "player_analyses", lambda self: (player,))
    rot = rotation()
    rot.actions_df = pd.DataFrame({"timestamp": [97_500, 99_000]})
    calls = []

    def make_rotation_df(actions, *, t_end_clip, return_clipped):
        """Return no actions in the shortest clipping, otherwise an action table."""
        assert actions is rot.actions_df and return_clipped
        calls.append(t_end_clip)
        return None if t_end_clip == 2.5 else pd.DataFrame({"n": [1]})

    rot.make_rotation_df = make_rotation_df
    result = SimpleNamespace(
        t=1,
        rotation_dps_support=np.array([0.0, 20.0, 40.0]),
        rotation_dps_distribution=np.array([0.25, 0.5, 0.25]),
        rotation_mean=20.0,
        rotation_variance=200.0,
        rotation_std=np.sqrt(200.0),
        rotation_skewness=0.0,
    )

    def analyze(ctx, tail, **kwargs):
        """Calculate the clipped segment with the shared total-damage settings."""
        assert ctx is player and kwargs.pop("compute_mgf") is False
        assert kwargs == party_calculation_settings(prepared.encounter_level)
        return result

    monkeypatch.setattr(kill_time, "rotation_analysis", analyze)
    full = PartyDamageDistribution(np.arange(400.0, 540.0, 20.0), np.array([0, 1, 4, 6, 4, 1, 0]) / 320.0, 460, 400, 0)
    hits = (LimitBreakHit(97_500, 1, 3), LimitBreakHit(99_000, 1, 5))
    mismatched_settings = party_calculation_settings(prepared.encounter_level)
    mismatched_settings["rotation_step"] = 1
    with pytest.raises(ValueError, match="sampling grid"):
        list(kill_time.iter_kill_time_distributions(prepared, {1: rot}, full, hits, settings=mismatched_settings))
    assert not calls
    shortened = dict(kill_time.iter_kill_time_distributions(prepared, {1: rot}, full, hits))
    assert calls == list(kill_time.KILL_TIME_CLIPS_SECONDS)
    assert shortened[2.5].mean == full.mean - 5
    assert shortened[5.0].mean == full.mean - 8 - result.rotation_mean
    assert shortened[5.0].variance == full.variance - result.rotation_variance

    rot.kill = False
    calls.clear()
    assert list(kill_time.iter_kill_time_distributions(prepared, {1: rot}, full, hits)) == []
    assert not calls
