"""Combine independent player distributions into party damage distributions."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from logging import DEBUG, ERROR, INFO, WARNING, getLogger
from typing import cast

import numpy as np
from numpy.typing import NDArray
from scipy.fft import irfft, next_fast_len, rfft
from scipy.signal import fftconvolve

from crit_app_v2.player_analysis.calculation.dps_distribution import (
    FloatArray,
    JobAnalysisResult,
)

FOURIER_REGULARIZATION = 1e-6
_MASS_WARNING_THRESHOLD = 1e-6
_MASS_ERROR_THRESHOLD = 1e-3
logger = getLogger(__name__)


@dataclass(frozen=True)
class PartyDamageDistribution:
    """Sampled party damage PDF and independently computed moments.

    Attributes
    ----------
    support
        Total damage values on the sampling grid.
    density
        Normalized probability density evaluated on the support.
    mean
        Expected total damage from the combined rotation moments.
    variance
        Variance of total damage.
    skewness
        Pearson skewness of total damage.
    """

    support: FloatArray
    density: FloatArray
    mean: float
    variance: float
    skewness: float

    def probability_diagnostics(self, damage: float) -> float:
        """Calculate the probability of reaching a given damage threshold.

        Parameters
        ----------
        damage
            Target total damage, typically the observed party damage.

        Returns
        -------
        float
            Probability between zero and one of dealing at least the target
            damage. For the full fight, its complement gives the observed
            damage percentile. For a shortened fight, it gives the probability
            of killing the encounter by the shortened cutoff.

        Notes
        -----
        Integrates the right tail of the normalized PDF with trapezoidal
        quadrature, interpolating the density at the requested threshold to
        avoid losing precision in small kill probabilities.
        """
        if damage <= self.support[0]:
            return 1.0
        if damage >= self.support[-1]:
            return 0.0
        index = int(np.searchsorted(self.support, damage, side="right"))
        area = float(np.trapezoid(self.density[index:], self.support[index:]))
        boundary_density = float(np.interp(damage, self.support, self.density))
        area += (
            float(self.support[index] - damage)
            * (boundary_density + float(self.density[index]))
            / 2
        )
        return min(max(area, 0.0), 1.0)

    def pdf_moments(self) -> tuple[float, float, float]:
        """Integrate the PDF's mean, variance and skewness for diagnostics.

        Returns
        -------
        tuple[float, float, float]
            Mean, variance and Pearson skewness integrated over the sampled PDF.
        """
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


def deconvolve_clipped_distribution(
    full: PartyDamageDistribution,
    clipping: PartyDamageDistribution | None,
    *,
    removed_limit_break_damage: float = 0,
    emit_diagnostic: Callable[..., None] | None = None,
) -> PartyDamageDistribution:
    """Estimate the retained damage PDF by regularized Fourier deconvolution.

    Parameters
    ----------
    full
        Full party damage distribution, including all Limit Break damage.
    clipping
        Convolved damage distribution of removed player actions, excluding LB.
        None represents an interval with no removed player actions.
    removed_limit_break_damage
        Fixed LB damage after the shortened fight's cutoff.
    emit_diagnostic
        Optional structured logger accepting the event name, log level and
        scalar mass correction metrics.

    Returns
    -------
    PartyDamageDistribution
        Normalized retained PDF with moments derived by cumulant subtraction.

    Raises
    ------
    ValueError
        If grids are incompatible or the inversion cannot produce a valid PDF.
    """
    if not np.isfinite(removed_limit_break_damage) or removed_limit_break_damage < 0:
        raise ValueError("Removed Limit Break damage must be finite and nonnegative.")
    if clipping is None:
        return PartyDamageDistribution(
            support=full.support - removed_limit_break_damage,
            density=full.density,
            mean=full.mean - removed_limit_break_damage,
            variance=full.variance,
            skewness=full.skewness,
        )

    step = float(full.support[1] - full.support[0])
    if not np.isclose(
        step, clipping.support[1] - clipping.support[0], rtol=1e-9, atol=1e-8
    ):
        raise ValueError(
            "Full and clipping distributions must use the same grid spacing."
        )
    size = full.density.size - clipping.density.size + 1
    if size <= 1:
        raise ValueError(
            "Clipping support must leave at least two retained support points."
        )

    variance = full.variance - clipping.variance
    if variance < -1e-12 * full.variance:
        raise ValueError("Clipping variance exceeds full party variance.")
    variance = max(variance, 0.0)
    third_moment = (
        full.skewness * full.variance**1.5 - clipping.skewness * clipping.variance**1.5
    )
    mean = full.mean - clipping.mean - removed_limit_break_damage

    # Convert sampled densities into discrete masses and pad for linear convolution.
    # SciPy's dispatch annotations do not describe the NumPy return types.
    fft_length = cast(int, cast(object, next_fast_len(full.density.size, real=True)))
    full_spectrum = cast(
        NDArray[np.complex128],
        cast(object, rfft(full.density / full.density.sum(), n=fft_length, workers=1)),
    )
    clipping_spectrum = cast(
        NDArray[np.complex128],
        cast(
            object,
            rfft(clipping.density / clipping.density.sum(), n=fft_length, workers=1),
        ),
    )
    power = np.abs(clipping_spectrum) ** 2
    spectrum = (
        full_spectrum * clipping_spectrum.conj() / (power + FOURIER_REGULARIZATION)
    )
    raw = cast(FloatArray, cast(object, irfft(spectrum, n=fft_length, workers=1)))
    if not np.isfinite(raw).all():
        raise ValueError("Fourier deconvolution produced nonfinite probability mass.")

    retained = raw[:size]
    negative_mass = -float(np.sum(retained, where=retained < 0))
    outside_mass = float(np.abs(raw[size:]).sum())
    corrected_mass = negative_mass + outside_mass
    level = INFO
    if corrected_mass > _MASS_ERROR_THRESHOLD:
        level = ERROR
    elif corrected_mass > _MASS_WARNING_THRESHOLD:
        level = WARNING
    if emit_diagnostic is not None:
        emit_diagnostic(
            "fourier_mass_correction",
            level,
            negative_mass=negative_mass,
            outside_mass=outside_mass,
            corrected_mass=corrected_mass,
        )
    else:
        logger.log(
            DEBUG if level == INFO else level,
            "Fourier deconvolution mass correction=%g (negative mass=%g, outside mass=%g)",
            corrected_mass,
            negative_mass,
            outside_mass,
        )
    if corrected_mass > _MASS_ERROR_THRESHOLD:
        raise ValueError(
            f"Fourier deconvolution mass correction {corrected_mass:g} exceeds "
            f"the error threshold {_MASS_ERROR_THRESHOLD:g} "
            f"(negative mass={negative_mass:g}, outside mass={outside_mass:g})."
        )
    density = np.maximum(retained, 0.0)
    origin = float(full.support[0] - clipping.support[0] - removed_limit_break_damage)
    support = origin + step * np.arange(size, dtype=np.float64)
    area = float(np.trapezoid(density, support))
    if not np.isfinite(area) or area <= 0:
        raise ValueError(
            "Deconvolved distribution must contain positive finite probability mass."
        )
    density /= area
    return PartyDamageDistribution(
        support=support,
        density=density,
        mean=mean,
        variance=variance,
        skewness=third_moment / variance**1.5 if variance else 0.0,
    )
