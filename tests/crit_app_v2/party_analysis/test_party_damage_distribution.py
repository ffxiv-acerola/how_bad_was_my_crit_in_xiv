"""Tests for combining full player damage distributions."""

from types import SimpleNamespace

import numpy as np
import pytest

from crit_app_v2.party_analysis import dps_distribution
from crit_app_v2.party_analysis.dps_distribution import calculate_party_distribution


def player(support, density, *, mean=1.0, variance=1.0, skewness=0.0, time=1):
    """Build a lightweight total-damage result with independent moments."""
    return SimpleNamespace(
        rotation_dps_support=np.array(support, dtype=float),
        rotation_dps_distribution=np.array(density, dtype=float),
        rotation_mean=mean,
        rotation_variance=variance,
        rotation_skewness=skewness,
        t=time,
    )


def test_convolution_preserves_origins_fixed_lb_and_moments():
    """Convolve independent player masses and shift by fixed Limit Break damage."""
    first = player([10, 12, 14], [0, 1, 0], mean=12, variance=4, skewness=0.5)
    second = player([20, 22, 24], [0, 1, 0], mean=22, variance=9, skewness=-0.1)
    result = calculate_party_distribution([first, second], limit_break_damage=7)
    np.testing.assert_array_equal(result.support, [37, 39, 41, 43, 45])
    assert np.trapezoid(result.density, result.support) == pytest.approx(1)
    assert np.trapezoid(result.support * result.density, result.support) == pytest.approx(41)
    assert result.mean == 41
    assert result.variance == 13
    assert result.skewness == pytest.approx((0.5 * 4**1.5 - 0.1 * 9**1.5) / 13**1.5)
    assert result.pdf_moments()[0] == pytest.approx(result.mean)


def test_single_player_is_supported():
    """A one-player distribution is normalized and shifted by Limit Break."""
    result = calculate_party_distribution([player([1, 2, 3], [0, 2, 0])], limit_break_damage=3)
    np.testing.assert_array_equal(result.support, [4, 5, 6])
    assert np.trapezoid(result.density, result.support) == pytest.approx(1)


def test_pdf_moments_are_independent_diagnostics():
    """Expose integrated moments without replacing the analytic moments."""
    result = calculate_party_distribution([player([0, 1, 2, 3, 4], [0, 1, 2, 1, 0], mean=3, variance=2)])
    assert result.pdf_moments() == pytest.approx((2, 0.5, 0))
    assert (result.mean, result.variance) == (3, 2)


@pytest.mark.parametrize(
    ("players", "lb"),
    [
        ([], 0),
        ([player([1, 2], [1, 1]), player([1, 3], [1, 1])], 0),
        ([player([1, 2], [1, 1], time=100)], 0),
        ([player([1, 2], [1, 1])], -1),
    ],
    ids=[
        "empty",
        "different-grids",
        "dps-units",
        "negative-lb",
    ],
)
def test_invalid_party_input_is_rejected(players, lb):
    """Reject invalid cross-player grids, units and fixed damage."""
    with pytest.raises(ValueError):
        calculate_party_distribution(players, limit_break_damage=lb)


@pytest.mark.parametrize("value", [0.0, float("nan"), float("inf")], ids=["zero", "nan", "infinite"])
def test_convolution_rejects_unstable_output(monkeypatch, value):
    """Reject a convolution that cannot be normalized."""
    monkeypatch.setattr(dps_distribution, "fftconvolve", lambda *args: np.array([value, value]))
    with pytest.raises(ValueError, match="convolution"):
        calculate_party_distribution([player([1, 2], [1, 1])])


def test_convolution_rejects_material_negative_mass(monkeypatch):
    """Do not silently clip a materially negative convolution result."""
    monkeypatch.setattr(dps_distribution, "fftconvolve", lambda *args: np.array([-0.1, 1.0]))
    with pytest.raises(ValueError, match="unstable"):
        calculate_party_distribution([player([1, 2], [1, 1])])
