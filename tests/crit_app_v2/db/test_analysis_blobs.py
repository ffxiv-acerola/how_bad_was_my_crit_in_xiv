"""Tests for persisted player-analysis blob files."""

import pickle
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from crit_app_v2.db.analysis_blobs import (
    load_distribution_blob,
    load_rotation_blob,
    save_player_analysis_blobs,
    save_rotation_blob,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import PlayerDpsDistribution


def test_blob_writer_saves_rotation_and_reduced_distribution(
    tmp_path: Path,
) -> None:
    """Write both named pickle blobs and preserve the typed distribution."""
    rotation = SimpleNamespace(
        rotation_df="test rotation",
        actions_df=None,
        fight_dps_time=90.0,
        fight_name="Fight",
        fight_start_time=0,
    )
    distribution = PlayerDpsDistribution(
        active_dps_t=90.0,
        analysis_t=100.0,
        rotation_mean=1500.0,
        rotation_variance=20.0,
        rotation_std=4.5,
        rotation_skewness=0.1,
        rotation_dps_distribution=np.array([0.1, 0.2, 0.1]),
        rotation_dps_support=np.array([1000.0, 1500.0, 2000.0]),
        unique_actions_distribution={},
    )

    save_player_analysis_blobs("analysis-id", rotation, distribution, tmp_path)

    loaded_rotation = load_rotation_blob("analysis-id", tmp_path)
    loaded_distribution = load_distribution_blob("analysis-id", tmp_path)
    assert loaded_rotation.rotation_df == "test rotation"
    assert isinstance(loaded_distribution, PlayerDpsDistribution)
    assert np.array_equal(loaded_distribution.rotation_dps_support, distribution.rotation_dps_support)


def test_loading_a_rotation_without_required_fields_fails(tmp_path: Path) -> None:
    """Reject a stored rotation that lacks the fields the workflow consumes."""
    save_rotation_blob("analysis-id", SimpleNamespace(rotation_df="only this"), tmp_path)

    with pytest.raises(ValueError, match="missing"):
        load_rotation_blob("analysis-id", tmp_path)


def test_loading_a_non_v2_distribution_fails(tmp_path: Path) -> None:
    """Reject a stored distribution that is not the v2 model, such as a legacy blob."""
    (tmp_path / "2026-11-30-job-analysis-data-analysis-id.pkl").write_bytes(pickle.dumps({"legacy": True}))

    with pytest.raises(ValueError, match="v2"):
        load_distribution_blob("analysis-id", tmp_path)
