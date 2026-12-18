"""Combine independent player distributions into party damage distributions."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import fftconvolve

from crit_app_v2.player_analysis.calculation.dps_distribution import (
    FloatArray,
    JobAnalysisResult,
)


@dataclass(frozen=True)
class PartyDamageDistribution:
    """Full-resolution party damage PDF and independently computed moments."""

    support: FloatArray
    density: FloatArray
    mean: float
    variance: float
    skewness: float

    def pdf_moments(self) -> tuple[float, float, float]:
        """Integrate the PDF's mean, variance and skewness for diagnostics."""
        mean = float(np.trapezoid(self.support * self.density, self.support))
        centered = self.support - mean
        variance = float(np.trapezoid(centered**2 * self.density, self.support))
        third = float(np.trapezoid(centered**3 * self.density, self.support))
        return mean, variance, third / variance**1.5 if variance > 0 else 0.0


def calculate_party_distribution(
    players: Sequence[JobAnalysisResult], *, limit_break_damage: float = 0
) -> PartyDamageDistribution:
    """Convolve player damage PDFs and add fixed Limit Break damage.

    Parameters
    ----------
    players
        Validated player calculation results in total-damage units (analysis time 1).
        Supports must use the same uniform spacing, but may start anywhere.
    limit_break_damage
        Effective landed Limit Break damage.

    Returns
    -------
    PartyDamageDistribution
        Normalized full-resolution density, support, and theoretical moments.

    Raises
    ------
    ValueError
        If units, grid spacing, or LB damage are invalid, or convolution is unstable.
    """
    if not players:
        raise ValueError("At least one player is required.")
    if not np.isfinite(limit_break_damage) or limit_break_damage < 0:
        raise ValueError("Limit Break damage must be finite and nonnegative.")

    mass = np.ones(1, dtype=np.float64)
    origin = float(limit_break_damage)
    step: float | None = None
    mean = float(limit_break_damage)
    variance = 0.0
    third_moment = 0.0

    for player in players:
        if player.t != 1:
            raise ValueError("Player distributions must be in total-damage units.")
        support = player.rotation_dps_support
        density = player.rotation_dps_distribution
        player_step = float(support[1] - support[0])
        if step is None:
            step = player_step
        elif not np.isclose(step, player_step, rtol=1e-9, atol=1e-8):
            raise ValueError("Player distributions must use the same grid spacing.")
        player_mass = np.maximum(density, 0.0)
        player_mass /= player_mass.sum()
        mass = fftconvolve(mass, player_mass)
        if not np.isfinite(mass).all() or mass.min() < -1e-10 * mass.max():
            raise ValueError("Party convolution produced unstable probability mass.")
        mass = np.maximum(mass, 0.0)
        total = float(mass.sum())
        if not np.isfinite(total) or total <= 0:
            raise ValueError("Party convolution produced invalid probability mass.")
        mass /= total
        origin += float(support[0])
        mean += player.rotation_mean
        variance += player.rotation_variance
        third_moment += player.rotation_skewness * player.rotation_variance**1.5

    assert step is not None
    support = origin + step * np.arange(mass.size, dtype=np.float64)
    area = float(np.trapezoid(mass, support))
    if not np.isfinite(area) or area <= 0:
        raise ValueError("Party distribution must contain positive finite mass.")
    return PartyDamageDistribution(
        support=support,
        density=mass / area,
        mean=mean,
        variance=variance,
        skewness=third_moment / variance**1.5 if variance else 0.0,
    )
