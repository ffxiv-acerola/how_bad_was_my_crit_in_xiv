"""Calculated party results and their compact display representation."""

from dataclasses import dataclass, replace

import numpy as np

from crit_app_v2.fflogs_encounters.limit_break import LimitBreakHit
from crit_app_v2.party_analysis.calculation.dps_distribution import (
    PartyDamageDistribution,
)
from crit_app_v2.player_analysis.calculation.player_calculation import PlayerCalculation


@dataclass(frozen=True)
class PartyAnalysisResult:
    """Party damage distributions and probabilities evaluated at full resolution.

    Attributes
    ----------
    observed_damage
        Total observed landed player and Limit Break damage.
    active_dps_time
        Party active DPS duration in seconds.
    fight_duration
        Elapsed seconds from the earliest player action to the recorded end.
    kill
        Whether FFLogs reports the fight as a kill.
    limit_break_hits
        Landed Limit Break events included in the analysis.
    full_distribution
        Total-damage PDF for the complete selected fight or phase.
    shortened_distributions
        Retained damage PDFs keyed by seconds shortened, for eligible kills.
    percentile
        Observed full-rotation damage percentile as a fraction.
    kill_probabilities
        Probability of reaching the observed damage, keyed by seconds shortened.
    """

    observed_damage: float
    active_dps_time: float
    fight_duration: float
    kill: bool
    limit_break_hits: tuple[LimitBreakHit, ...]
    full_distribution: PartyDamageDistribution
    shortened_distributions: dict[float, PartyDamageDistribution]
    percentile: float
    kill_probabilities: dict[float, float]

    def compact(self, size: int = 5000) -> "PartyAnalysisResult":
        """Reduce the PDFs for storage, preserving full-resolution probabilities.

        Parameters
        ----------
        size
            Maximum number of sampled support points per distribution.

        Returns
        -------
        PartyAnalysisResult
            A result with reduced PDFs and the original moments and probabilities.

        Raises
        ------
        ValueError
            If the target size or a reduced distribution is invalid.
        """
        return replace(
            self,
            full_distribution=_compact_distribution(self.full_distribution, size),
            shortened_distributions={
                seconds: _compact_distribution(distribution, size)
                for seconds, distribution in self.shortened_distributions.items()
            },
        )


def _compact_distribution(
    distribution: PartyDamageDistribution, size: int
) -> PartyDamageDistribution:
    """Resample a trusted party PDF and preserve its independently computed moments.

    Parameters
    ----------
    distribution
        Normalized party damage PDF to reduce for display.
    size
        Maximum number of support points in the reduced PDF.

    Returns
    -------
    PartyDamageDistribution
        Distribution on the reduced grid, or the original if already small enough.

    Raises
    ------
    ValueError
        If the requested size is less than two or normalization fails.
    """
    if size < 2:
        raise ValueError("Reduced distribution size must be at least two.")
    if distribution.support.size <= size:
        return distribution
    support = np.linspace(distribution.support[0], distribution.support[-1], size)
    density = np.interp(support, distribution.support, distribution.density)
    area = float(np.trapezoid(density, support))
    if not np.isfinite(area) or area <= 0:
        raise ValueError("Reduced party distribution must have positive finite mass.")
    return replace(distribution, support=support, density=density / area)


@dataclass(frozen=True)
class PartyCalculation:
    """Full player calculations and their calculated party result.

    Attributes
    ----------
    players
        Full-resolution calculations keyed by trusted player ID.
    result
        Full party damage distributions and probabilities before compaction.
    """

    players: dict[int, PlayerCalculation]
    result: PartyAnalysisResult
