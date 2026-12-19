"""Tests for combining full player damage distributions."""

import json
import logging
from functools import partial
from types import SimpleNamespace

import numpy as np
import pytest

from crit_app_v2.party_analysis.calculation import dps_distribution
from crit_app_v2.party_analysis.calculation.dps_distribution import calculate_party_distribution
from crit_app_v2.party_analysis.diagnostics import PartyDiagnostics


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


def test_fourier_deconvolution_recovers_asymmetric_retained_distribution():
    """Recover a known non-symmetric convolution with irregular support origins and fixed LB."""
    retained = player(np.arange(10.0, 16.0), [0, 1, 4, 2, 1, 0], mean=12.375, variance=0.734375, skewness=0.2)
    tail = player(np.arange(3.0, 7.0), [0, 2, 1, 0], mean=4.333, variance=0.222, skewness=0.7)
    direct = calculate_party_distribution([retained], limit_break_damage=7)
    full = calculate_party_distribution([retained, tail], limit_break_damage=12)
    clipping = calculate_party_distribution([tail])
    recovered = dps_distribution.deconvolve_clipped_distribution(full, clipping, removed_limit_break_damage=5)
    np.testing.assert_allclose(recovered.support, direct.support)
    # Regularized inversion introduces a small bias even for exact convolution inputs.
    np.testing.assert_allclose(recovered.density, direct.density, atol=1e-6)
    assert recovered.pdf_moments() == pytest.approx(direct.pdf_moments(), abs=1e-6)
    assert (recovered.mean, recovered.variance, recovered.skewness) == pytest.approx(
        (direct.mean, direct.variance, direct.skewness)
    )


def test_fourier_deconvolution_without_clipped_actions_shifts_only_lb():
    """An empty clipping is an identity distribution with an optional fixed damage shift."""
    full = calculate_party_distribution([player([10, 11, 12], [0, 1, 0])], limit_break_damage=8)
    result = dps_distribution.deconvolve_clipped_distribution(full, None, removed_limit_break_damage=5)
    np.testing.assert_array_equal(result.support, full.support - 5)
    np.testing.assert_array_equal(result.density, full.density)
    assert result.mean == full.mean - 5
    assert result.variance == full.variance


@pytest.mark.parametrize(
    "case",
    ["grid", "size", "variance", "lb", "nonfinite", "zero-mass"],
    ids=["grid", "size", "variance", "lb", "nonfinite", "zero-mass"],
)
def test_invalid_deconvolution_is_rejected(case, monkeypatch):
    """Reject incompatible inputs or inversion results that cannot form a retained PDF."""
    full = calculate_party_distribution([player([0, 1, 2, 3, 4], [0, 1, 2, 1, 0], variance=2)])
    clipping = calculate_party_distribution([player([0, 1, 2], [0, 1, 0])])
    lb = 0
    if case == "grid":
        clipping = calculate_party_distribution([player([0, 2, 4], [0, 1, 0])])
    elif case == "size":
        clipping = full
    elif case == "variance":
        clipping = calculate_party_distribution([player([0, 1, 2], [0, 1, 0], variance=3)])
    elif case == "lb":
        lb = -1
    elif case == "nonfinite":
        monkeypatch.setattr(dps_distribution, "irfft", lambda *args, **kwargs: np.full(5, np.nan))
    else:
        monkeypatch.setattr(dps_distribution, "irfft", lambda *args, **kwargs: np.zeros(5))
    with pytest.raises(ValueError):
        dps_distribution.deconvolve_clipped_distribution(full, clipping, removed_limit_break_damage=lb)


@pytest.mark.parametrize(
    ("negative_mass", "outside_mass", "outcome"),
    [
        (1e-7, 1e-7, "accept"),
        (1e-6, 0.0, "accept"),
        (6e-7, 6e-7, "warn"),
        (0.0, 1e-3, "warn"),
        (6e-4, 6e-4, "error"),
        (2e-3, 0.0, "error"),
        (0.0, 2e-3, "error"),
    ],
    ids=[
        "small",
        "warning-boundary",
        "combined-warning",
        "error-boundary",
        "combined-error",
        "negative-error",
        "outside-error",
    ],
)
@pytest.mark.parametrize("structured", [True, False], ids=["party-diagnostics", "standalone"])
def test_deconvolution_mass_correction_tolerances(
    negative_mass, outside_mass, outcome, monkeypatch, caplog, structured
):
    """Report mass corrections at the appropriate severity, even when rejected."""
    full = calculate_party_distribution([player([0, 1, 2, 3, 4], [0, 1, 2, 1, 0], variance=2)])
    clipping = calculate_party_distribution([player([0, 1, 2], [0, 1, 0])])
    raw = np.array([-negative_mass, 1 + negative_mass + outside_mass, 0, -outside_mass, 0])
    monkeypatch.setattr(dps_distribution, "irfft", lambda *args, **kwargs: raw)

    diagnostics = PartyDiagnostics("party", "run", "report", 1, 2, 0) if structured else None
    emit_diagnostic = partial(diagnostics.emit, seconds_shortened=2.5) if diagnostics is not None else None
    logger_name = "crit_app_v2.party_analysis.diagnostics" if structured else dps_distribution.__name__
    with caplog.at_level(logging.DEBUG, logger=logger_name):
        if outcome == "error":
            with pytest.raises(ValueError, match="mass correction.*error threshold"):
                dps_distribution.deconvolve_clipped_distribution(full, clipping, emit_diagnostic=emit_diagnostic)
        else:
            result = dps_distribution.deconvolve_clipped_distribution(full, clipping, emit_diagnostic=emit_diagnostic)
            assert np.trapezoid(result.density, result.support) == pytest.approx(1)
            assert np.all(result.density >= 0)
    records = [record for record in caplog.records if record.name == logger_name]
    assert len(records) == 1
    expected_level = {
        "accept": logging.INFO if structured else logging.DEBUG,
        "warn": logging.WARNING,
        "error": logging.ERROR,
    }[outcome]
    assert records[0].levelno == expected_level
    if structured:
        event = json.loads(records[0].message)
        assert event["stage"] == "fourier_mass_correction"
        assert event["run_id"] == "run" and event["seconds_shortened"] == 2.5
        assert event["negative_mass"] == pytest.approx(negative_mass)
        assert event["outside_mass"] == pytest.approx(outside_mass)
        assert event["corrected_mass"] == pytest.approx(negative_mass + outside_mass)
