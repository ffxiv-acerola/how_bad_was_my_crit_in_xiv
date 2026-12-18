"""Verify the boundary between full player calculations and display storage."""

from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from crit_app_v2.db import analysis_blobs
from crit_app_v2.game_data import Job, Role
from crit_app_v2.player_analysis.calculation import player_calculation
from crit_app_v2.player_analysis.calculation.dps_distribution import prepare_rotation_result
from crit_app_v2.player_analysis.persistence import save as save_player_analysis


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"rotation_dps_support": np.array([0, 1, 3])}, "uniformly"),
        ({"rotation_dps_distribution": np.zeros(3)}, "positive finite mass"),
        ({"rotation_dps_distribution": np.array([0, np.nan, 0])}, "finite"),
        ({"rotation_dps_support": np.array([0, 1])}, "equal lengths"),
        ({"rotation_mean": np.inf}, "moments"),
        ({"rotation_variance": -1}, "nonnegative"),
        ({"rotation_std": -1}, "nonnegative"),
    ],
    ids=["nonuniform", "zero-mass", "nan-density", "length", "moment", "variance", "std"],
)
@pytest.mark.parametrize("trim", [True, False], ids=["trimmed", "raw-snapshot"])
def test_rotation_validation_rejects_invalid_results(changes, message, trim):
    """Reject malformed analyzer output at the player calculation boundary."""
    fields = dict(
        rotation_dps_support=np.array([0, 1, 2]),
        rotation_dps_distribution=np.array([0, 1, 0]),
        rotation_mean=1.0,
        rotation_variance=1.0,
        rotation_std=1.0,
        rotation_skewness=0.0,
    )
    fields.update(changes)
    with pytest.raises(ValueError, match=message):
        prepare_rotation_result(SimpleNamespace(**fields), trim=trim)


@pytest.mark.parametrize("analysis_time", [100.0, 1.0], ids=["active-dps", "total-damage"])
def test_player_calculation_keeps_full_resolution_until_save(
    make_prepared, monkeypatch, tmp_path, analysis_time
) -> None:
    """Keep the original arrays for aggregation and save only active-time DPS."""
    prepared = make_prepared(Role.TANK, Job.WARRIOR)
    rotation = SimpleNamespace(
        rotation_df=pd.DataFrame({"action": ["test"]}),
        fight_dps_time=100.0,
    )
    raw_support = np.linspace(1000, 2000, 1000)
    raw_result = SimpleNamespace(
        t=analysis_time,
        rotation_mean=1500.0,
        rotation_variance=1.0,
        rotation_std=1.0,
        rotation_skewness=0.0,
        rotation_dps_distribution=np.ones_like(raw_support),
        rotation_dps_support=raw_support,
        unique_actions_distribution={},
    )

    def analyze(_prepared, rotation_df, duration, **_settings):
        """Return the full calculation for this rotation and duration."""
        assert rotation_df is rotation.rotation_df
        assert duration == analysis_time
        return raw_result

    monkeypatch.setattr(player_calculation, "rotation_analysis", analyze)
    monkeypatch.setattr(
        save_player_analysis,
        "save_distribution_blob",
        partial(analysis_blobs.save_distribution_blob, blob_uri=tmp_path),
    )
    result = player_calculation.calculate_player_analysis(prepared, rotation=rotation, analysis_time=analysis_time)
    assert result.job_result is raw_result
    assert result.job_result.rotation_dps_support.size == 1000

    if analysis_time == rotation.fight_dps_time:
        saved = save_player_analysis.save_player_distribution("test-id", result)
        assert saved.rotation_dps_support.size < raw_support.size
        restored = analysis_blobs.load_distribution_blob("test-id", tmp_path)
        np.testing.assert_array_equal(restored.rotation_dps_support, saved.rotation_dps_support)
        assert result.job_result.rotation_dps_support.size == 1000
    else:
        with pytest.raises(ValueError, match="active-time DPS"):
            save_player_analysis.save_player_distribution("test-id", result)
        with pytest.raises(FileNotFoundError):
            analysis_blobs.load_distribution_blob("test-id", tmp_path)


@pytest.mark.parametrize("retain_action_moments", [False, True], ids=["normal", "snapshot"])
def test_calculation_trims_tails_without_reducing_sampling(make_prepared, monkeypatch, retain_action_moments):
    """Trim rotation and action tails, preserving raw arrays for development snapshots."""
    prepared = make_prepared(Role.TANK, Job.WARRIOR)
    support = np.linspace(-10, 10, 2001)
    density = np.exp(-(support**2) / 2)
    result = SimpleNamespace(
        t=100,
        rotation_mean=0.0,
        rotation_variance=1.0,
        rotation_std=1.0,
        rotation_skewness=0.0,
        rotation_dps_support=support,
        rotation_dps_distribution=density,
        unique_actions_distribution={"action": {"support": support, "dps_distribution": density}},
    )
    monkeypatch.setattr(player_calculation, "rotation_analysis", lambda *args, **kwargs: result)
    rotation = SimpleNamespace(rotation_df=pd.DataFrame(), fight_dps_time=100)
    actual = player_calculation.calculate_player_analysis(
        prepared, rotation=rotation, retain_action_moments=retain_action_moments
    ).job_result
    action = actual.unique_actions_distribution["action"]
    if retain_action_moments:
        assert actual.rotation_dps_support is support
        assert action["support"] is support
    else:
        assert 500 < len(actual.rotation_dps_support) < len(support)
        assert not np.shares_memory(actual.rotation_dps_support, support)
        assert not np.shares_memory(action["support"], support)
        assert np.trapezoid(actual.rotation_dps_distribution, actual.rotation_dps_support) == pytest.approx(1.0)
        assert np.trapezoid(action["dps_distribution"], action["support"]) == pytest.approx(1.0)
