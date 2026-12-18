"""Tests for validated, compact player DPS distribution data."""

import pickle
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from crit_app_v2.player_analysis.calculation.dps_distribution import (
    ActionDistribution,
    PlayerDpsDistribution,
    _reduce_distribution,
    _validated_array,
    get_dps_percentile,
    trim_distribution,
)


def _job_result(size: int = 6001) -> SimpleNamespace:
    """Build a lightweight rotation result with large sampled arrays."""
    support = np.linspace(1000, 2000, size)
    density = np.linspace(0.1, 0.2, size)
    return SimpleNamespace(
        t=120.0,
        rotation_mean=1500.0,
        rotation_variance=20.0,
        rotation_std=4.5,
        rotation_skewness=0.1,
        rotation_dps_distribution=density,
        rotation_dps_support=support,
        unique_actions_distribution={
            "Test Action": {
                "support": support,
                "dps_distribution": density,
            }
        },
    )


def test_factory_stores_only_reduced_distribution_arrays() -> None:
    """Store normalized rotation and action PDFs in at most 500 samples."""
    result = PlayerDpsDistribution.from_job_analysis(_job_result(), 115.0)

    assert result.rotation_dps_distribution.shape == (500,)
    assert result.rotation_dps_support.shape == (500,)
    action = result.unique_actions_distribution["Test Action"]
    assert isinstance(action, ActionDistribution)
    assert action.support.shape == (500,)
    assert action.dps_distribution.shape == (500,)
    assert result.rotation_dps_support[[0, -1]].tolist() == [1000.0, 2000.0]
    assert np.trapezoid(result.rotation_dps_distribution, result.rotation_dps_support) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "field,value",
    [
        ("rotation_dps_distribution", np.array([0.1, np.nan, 0.2])),
        ("rotation_dps_support", np.array([1.0, np.inf, 3.0])),
    ],
    ids=["rotation-pdf-nan", "rotation-support-infinite"],
)
def test_rotation_arrays_reject_non_finite_values(field: str, value: np.ndarray) -> None:
    """Reject NaN and infinite values in rotation distribution arrays."""
    job = _job_result(size=3)
    setattr(job, field, value)

    with pytest.raises(ValueError, match="finite"):
        PlayerDpsDistribution.from_job_analysis(job, 100.0)


def test_action_distribution_rejects_nan_values() -> None:
    """Reject NaN values in an individual action's PDF."""
    with pytest.raises(ValidationError, match="finite"):
        ActionDistribution(
            support=np.array([1.0, 2.0, 3.0]),
            dps_distribution=np.array([0.1, np.nan, 0.2]),
        )


def test_distribution_rejects_mismatched_array_lengths() -> None:
    """Require matching rotation density and support array lengths."""
    job = _job_result(size=3)
    job.rotation_dps_distribution = np.array([0.1, 0.2])

    with pytest.raises(ValueError, match="equal lengths"):
        PlayerDpsDistribution.from_job_analysis(job, 100.0)


def test_model_pickle_round_trip_preserves_reduced_fields() -> None:
    """Pickle compact distributions while retaining all named fields."""
    model = PlayerDpsDistribution.from_job_analysis(_job_result(), 115.0)

    loaded = pickle.loads(pickle.dumps(model))

    assert loaded.model_dump().keys() == model.model_dump().keys()
    assert np.array_equal(loaded.rotation_dps_distribution, model.rotation_dps_distribution)
    assert loaded.unique_actions_distribution["Test Action"].support.shape == (500,)


@pytest.mark.parametrize(
    ("dps", "expected"),
    [(100.0, 25.0), (150.0, 75.0), (200.0, 100.0), (1.0, 25.0), (10_000.0, 100.0)],
    ids=["first-point", "middle", "last-point", "below-support", "above-support"],
)
def test_dps_percentile_uses_the_nearest_support_point(dps: float, expected: float) -> None:
    """Return the cumulative probability at the support point closest to the DPS."""
    support = np.array([100.0, 150.0, 200.0])
    density = np.array([0.005, 0.01, 0.005])

    assert get_dps_percentile(dps, density, support) == pytest.approx(expected)


def test_percentile_does_not_exceed_100_with_nonzero_endpoints() -> None:
    """Keep the percentile valid when rectangular sampling exceeds unit area."""
    support = np.array([0.0, 1.0, 2.0])
    density = np.array([0.25, 0.75, 0.25])

    assert get_dps_percentile(2.0, density, support) == 100.0


@pytest.mark.parametrize(
    ("density", "support"),
    [
        (np.array([0.1, 0.2]), np.array([1.0, 2.0, 3.0])),
        (np.array([0.1]), np.array([1.0])),
        (np.array([0.1, 0.2]), np.array([2.0, 1.0])),
        (np.array([0.1, np.nan]), np.array([1.0, 2.0])),
    ],
    ids=["length-mismatch", "single-point", "decreasing-support", "non-finite-density"],
)
def test_dps_percentile_rejects_unusable_distributions(density, support) -> None:
    """Reject distributions that cannot define a percentile."""
    with pytest.raises(ValueError):
        get_dps_percentile(100.0, density, support)


@pytest.mark.parametrize(
    "support",
    [np.array([1.0, 1.0, 2.0]), np.array([3.0, 2.0, 1.0])],
    ids=["repeated", "decreasing"],
)
def test_reduction_requires_strictly_increasing_support(support) -> None:
    """Reject support values that are not strictly increasing."""
    with pytest.raises(ValueError, match="increasing"):
        _reduce_distribution(np.array([0.1, 0.2, 0.3]), support, 2)


def test_trimming_preserves_grid_and_normalizes() -> None:
    """Trim the 1e-8 relative-density tails without reducing the grid."""
    support = np.linspace(-8.0, 8.0, 1601)
    density = np.exp(-(support**2) / 2.0)

    reduced_density, reduced_support = trim_distribution(density, support)

    assert len(reduced_density) == len(reduced_support) > 3
    assert not np.shares_memory(reduced_support, support)
    assert np.allclose(np.diff(reduced_support), np.diff(support)[0])
    assert reduced_support[0] > support[0]
    assert reduced_support[-1] < support[-1]
    endpoint_density = np.interp(reduced_support[[0, -1]], support, density)
    assert np.all(endpoint_density >= density.max() * 1e-8)
    assert np.trapezoid(reduced_density, reduced_support) == pytest.approx(1.0)


def test_reduction_clips_negative_fft_noise() -> None:
    """Clip negative numerical artifacts before interpolating and normalizing."""
    support = np.linspace(0.0, 10.0, 1001)
    density = np.exp(-((support - 5.0) ** 2))
    density[0] = -1e-20
    density[-1] = -1e-20

    reduced_density, reduced_support = _reduce_distribution(density, support, 500)

    assert len(reduced_density) == 500
    assert np.all(reduced_density >= 0.0)
    assert np.trapezoid(reduced_density, reduced_support) == pytest.approx(1.0)


def test_reduction_rejects_distribution_without_positive_mass() -> None:
    """Reject an all-zero PDF rather than saving a non-normalizable curve."""
    with pytest.raises(ValueError, match="positive probability density"):
        _reduce_distribution(np.zeros(3), np.array([1.0, 2.0, 3.0]), 500)


@pytest.mark.parametrize(
    ("density", "size", "message"),
    [
        (np.array([1.0, 1.0]), 1, "size must be at least two"),
    ],
    ids=["output-size-too-small"],
)
def test_reduction_rejects_unrepresentable_distribution(density: np.ndarray, size: int, message: str) -> None:
    """Reject cutoff results and output sizes that cannot represent a PDF."""
    with pytest.raises(ValueError, match=message):
        _reduce_distribution(density, np.arange(len(density), dtype=float), size)


@pytest.mark.parametrize("value", [[[1.0, 2.0]], [1.0]], ids=["two-dimensional", "single-value"])
def test_validated_array_rejects_wrong_shapes(value) -> None:
    """Reject arrays that are not one-dimensional with at least two values."""
    with pytest.raises(ValueError):
        _validated_array(value)


def test_trimming_rejects_single_retained_point() -> None:
    """Reject an isolated peak that cannot define a sampled density."""
    with pytest.raises(ValueError, match="at least two support values"):
        trim_distribution(np.array([0.0, 1.0, 0.0]), np.arange(3.0))


def test_reduction_keeps_previously_trimmed_endpoints() -> None:
    """Reduce sampling without applying another relative-density cutoff."""
    support = np.arange(5.0)
    density = np.array([1e-9, 0.2, 1.0, 0.2, 1e-9])
    _, reduced_support = _reduce_distribution(density, support, 3)
    np.testing.assert_array_equal(reduced_support, [0.0, 2.0, 4.0])


def test_trimming_preserves_one_hit_mixture_with_nonzero_endpoints() -> None:
    """Preserve the support of a one-hit normal/crit/direct/crit-direct mixture."""
    support = np.arange(90.0, 231.0)
    # Each outcome contributes its multinomial probability to a uniform roll
    # range. The gaps and unequal endpoint densities are intentional.
    outcomes = (
        (90, 110, 0.55),
        (135, 165, 0.25),
        (112, 138, 0.15),
        (188, 230, 0.05),
    )
    density = np.zeros_like(support)
    for lower, upper, probability in outcomes:
        mask = (support >= lower) & (support <= upper)
        density[mask] += probability / (upper - lower)

    trimmed_density, trimmed_support = trim_distribution(density, support)

    np.testing.assert_array_equal(trimmed_support, support)
    assert trimmed_density[0] > 0
    assert trimmed_density[-1] > 0
    np.testing.assert_allclose(trimmed_density, density / np.trapezoid(density, support))
    assert np.trapezoid(trimmed_density, trimmed_support) == pytest.approx(1.0)
