"""Validated and compact DPS distribution data for player analyses."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, ClassVar, Protocol, cast

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if TYPE_CHECKING:
    from crit_app_v2.player_analysis.calculation.rotation_table import (
        RotationTableResult,
    )

FloatArray = npt.NDArray[np.float64]
_DENSITY_RELATIVE_CUTOFF = 1e-8


def _validated_array(value: object) -> FloatArray:
    """Convert array-like input to a finite, one-dimensional float array."""
    array = cast(FloatArray, np.asarray(value, dtype=np.float64))
    if array.ndim != 1:
        raise ValueError("Distribution arrays must be one-dimensional.")
    if not np.isfinite(array).all():
        raise ValueError("Distribution arrays must contain only finite values.")
    if len(array) < 2:
        raise ValueError("Distribution arrays must contain at least two values.")
    return array


def _validated_distribution_arrays(
    distribution: object, support: object, *, uniform: bool = False
) -> tuple[FloatArray, FloatArray]:
    """Validate paired PDF arrays and an increasing, optionally uniform support."""
    distribution = _validated_array(distribution)
    support = _validated_array(support)
    if len(distribution) != len(support):
        raise ValueError("Distribution and support arrays must have equal lengths.")
    spacing = np.diff(support)
    if np.any(spacing <= 0):
        raise ValueError("Distribution support must be strictly increasing.")
    if uniform and not np.allclose(spacing, spacing[0], rtol=1e-9, atol=1e-8):
        raise ValueError("Rotation support must be uniformly increasing.")
    return distribution, support


def _trim_validated_distribution(
    distribution: FloatArray, support: FloatArray
) -> tuple[FloatArray, FloatArray]:
    """Trim and normalize an already validated PDF without copying dropped tails."""
    peak = float(distribution.max())
    if peak <= 0:
        raise ValueError("Distribution must have positive finite mass.")
    significant = distribution >= peak * _DENSITY_RELATIVE_CUTOFF
    start = int(significant.argmax())
    stop = len(significant) - int(significant[::-1].argmax())
    if stop - start < 2:
        raise ValueError("Distribution cutoff must retain at least two support values.")
    trimmed_support = support[start:stop].copy()
    trimmed_density = np.maximum(distribution[start:stop], 0.0)
    area = float(np.trapezoid(trimmed_density, trimmed_support))
    if not np.isfinite(area) or area <= 0:
        raise ValueError("Distribution must have positive finite probability mass.")
    trimmed_density /= area
    return trimmed_density, trimmed_support


def trim_distribution(
    distribution: object, support: object
) -> tuple[FloatArray, FloatArray]:
    """Validate and trim low-density outer tails while preserving the support grid."""
    return _trim_validated_distribution(
        *_validated_distribution_arrays(distribution, support)
    )


def _reduce_distribution(
    distribution: object, support: object, size: int
) -> tuple[FloatArray, FloatArray]:
    """Resample a validated PDF for display and normalize the result."""
    distribution, support = _validated_distribution_arrays(distribution, support)
    if size < 2:
        raise ValueError("Reduced distribution size must be at least two.")
    density = np.maximum(distribution, 0.0)
    if density.max() <= 0:
        raise ValueError("Distribution must have positive probability density.")
    reduced_support = np.linspace(support[0], support[-1], num=min(size, len(support)))
    reduced_density = np.interp(reduced_support, support, density)
    area = float(np.trapezoid(reduced_density, reduced_support))
    if not np.isfinite(area) or area <= 0:
        raise ValueError("Distribution must have positive finite probability mass.")
    return reduced_density / area, reduced_support


def trim_action_distributions(result: "JobAnalysisResult") -> None:
    """Replace the result's individual action arrays with trimmed copies."""
    for action in result.unique_actions_distribution.values():
        action["dps_distribution"], action["support"] = trim_distribution(
            action["dps_distribution"], action["support"]
        )


class ActionDistributionInput(Protocol):
    """Raw array mapping required from one action distribution."""

    def __getitem__(self, key: str) -> object:
        """Return a raw support or density array by name."""

    def __setitem__(self, key: str, value: object) -> None:
        """Replace a raw support or density array."""


class JobAnalysisResult(Protocol):
    """Distribution fields consumed from an ``ffxiv_stats`` result."""

    t: float
    rotation_mean: float
    rotation_variance: float
    rotation_std: float
    rotation_skewness: float
    rotation_dps_distribution: FloatArray
    rotation_dps_support: FloatArray
    unique_actions_distribution: Mapping[str, ActionDistributionInput]


def prepare_rotation_result(result: JobAnalysisResult) -> float:
    """Validate and trim a rotation PDF, returning discarded discrete mass.

    Parameters
    ----------
    result
        Full-resolution analyzer result whose rotation PDF and support are
        replaced in place with normalized, trimmed arrays.

    Returns
    -------
    float
        Fraction of positive discrete probability mass discarded by trimming
        the outer tails.

    Raises
    ------
    ValueError
        If the rotation arrays, support grid, probability mass or moments are invalid.
    """
    density, support = _validated_distribution_arrays(
        result.rotation_dps_distribution, result.rotation_dps_support, uniform=True
    )
    if not np.isfinite(
        [
            result.rotation_mean,
            result.rotation_variance,
            result.rotation_std,
            result.rotation_skewness,
        ]
    ).all():
        raise ValueError("Rotation moments must be finite.")
    if result.rotation_variance < 0 or result.rotation_std < 0:
        raise ValueError(
            "Rotation variance and standard deviation must be nonnegative."
        )
    trimmed_density, trimmed_support = _trim_validated_distribution(density, support)
    start = int(np.searchsorted(support, trimmed_support[0]))
    stop = start + len(trimmed_support)
    left, right = density[:start], density[stop:]
    discarded = float(np.sum(left, where=left > 0) + np.sum(right, where=right > 0))
    mass = float(np.sum(density, where=density > 0))
    result.rotation_dps_distribution = trimmed_density
    result.rotation_dps_support = trimmed_support
    return discarded / mass


class ActionDistribution(BaseModel):
    """Compact probability distribution for one unique action."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True)
    support: FloatArray
    dps_distribution: FloatArray
    _array_size: ClassVar[int] = 500

    @field_validator("support", "dps_distribution", mode="before")
    @classmethod
    def validate_array(cls, value: object) -> FloatArray:
        """Validate array shape and reject NaN or infinite values."""
        return _validated_array(value)

    @model_validator(mode="after")
    def validate_distribution(self) -> "ActionDistribution":
        """Validate and normalize paired action distribution arrays."""
        if len(self.dps_distribution) != len(self.support):
            raise ValueError("Distribution and support arrays must have equal lengths.")
        if np.any(np.diff(self.support) <= 0):
            raise ValueError("Distribution support must be strictly increasing.")
        density = np.maximum(self.dps_distribution, 0.0)
        area = float(np.trapezoid(density, self.support))
        if not np.isfinite(area) or area <= 0:
            raise ValueError("Distribution must have positive finite probability mass.")
        self.dps_distribution = density / area
        return self


class PlayerDpsDistribution(BaseModel):
    """Analysis statistics and compact DPS distributions for one player."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        arbitrary_types_allowed=True, extra="forbid"
    )

    active_dps_t: float = Field(gt=0, allow_inf_nan=False)
    analysis_t: float = Field(gt=0, allow_inf_nan=False)
    rotation_mean: float = Field(allow_inf_nan=False)
    rotation_variance: float = Field(ge=0, allow_inf_nan=False)
    rotation_std: float = Field(ge=0, allow_inf_nan=False)
    rotation_skewness: float = Field(allow_inf_nan=False)
    rotation_dps_distribution: FloatArray
    rotation_dps_support: FloatArray
    unique_actions_distribution: dict[str, ActionDistribution]

    _rotation_array_size: ClassVar[int] = 500

    @field_validator("rotation_dps_distribution", "rotation_dps_support", mode="before")
    @classmethod
    def validate_rotation_array(cls, value: object) -> FloatArray:
        """Validate rotation array shape and reject NaN or infinite values."""
        return _validated_array(value)

    @model_validator(mode="after")
    def validate_rotation_distribution(self) -> "PlayerDpsDistribution":
        """Validate and normalize paired rotation distribution arrays."""
        if len(self.rotation_dps_distribution) != len(self.rotation_dps_support):
            raise ValueError("Distribution and support arrays must have equal lengths.")
        if np.any(np.diff(self.rotation_dps_support) <= 0):
            raise ValueError("Distribution support must be strictly increasing.")
        density = np.maximum(self.rotation_dps_distribution, 0.0)
        area = float(np.trapezoid(density, self.rotation_dps_support))
        if not np.isfinite(area) or area <= 0:
            raise ValueError("Distribution must have positive finite probability mass.")
        self.rotation_dps_distribution = density / area
        return self

    @classmethod
    def from_job_analysis(
        cls,
        job_analysis: object,
        active_dps_time: float,
        *,
        analysis_time: float | None = None,
    ) -> "PlayerDpsDistribution":
        """Create a compact model from an ``ffxiv_stats`` rotation result.

        Parameters
        ----------
        job_analysis
            Result returned by the role-specific ``ffxiv_stats`` job analysis.
        active_dps_time
            Duration used to normalize the observed DPS.
        analysis_time
            Optional output normalization duration. Defaults to the original
            result's duration; set to active DPS time to convert total damage.

        Returns
        -------
        PlayerDpsDistribution
            Validated model containing normalized, truncated, interpolated arrays.

        Raises
        ------
        ValueError
            If the output normalization time or distribution arrays are invalid.
        """
        result = cast(JobAnalysisResult, job_analysis)
        target_time = result.t if analysis_time is None else analysis_time
        if not np.isfinite(target_time) or target_time <= 0:
            raise ValueError(
                "Distribution normalization time must be positive and finite."
            )
        scale = result.t / target_time
        action_distributions: dict[str, ActionDistribution] = {}
        for action, values in result.unique_actions_distribution.items():
            density, support = _reduce_distribution(
                values["dps_distribution"],
                values["support"],
                ActionDistribution._array_size,
            )
            action_distributions[action] = ActionDistribution(
                support=support * scale, dps_distribution=density / scale
            )
        density, support = _reduce_distribution(
            result.rotation_dps_distribution,
            result.rotation_dps_support,
            cls._rotation_array_size,
        )
        return cls(
            active_dps_t=active_dps_time,
            analysis_t=target_time,
            rotation_mean=result.rotation_mean * scale,
            rotation_variance=result.rotation_variance * scale**2,
            rotation_std=result.rotation_std * scale,
            rotation_skewness=result.rotation_skewness,
            rotation_dps_distribution=density / scale,
            rotation_dps_support=support * scale,
            unique_actions_distribution=action_distributions,
        )


def percentile_cdf(distribution: FloatArray, support: FloatArray) -> FloatArray:
    """Calculate cumulative probabilities for a sampled PDF.

    Parameters
    ----------
    distribution
        Probability density values sampled over ``support``.
    support
        Increasing DPS values corresponding to the PDF samples.

    Returns
    -------
    FloatArray
        Cumulative probability at each support value.
    """
    if len(distribution) != len(support) or len(support) < 2:
        raise ValueError(
            "Distribution and support must have equal lengths of at least two."
        )
    dx = float(support[1] - support[0])
    if dx <= 0 or not np.isfinite(distribution).all():
        raise ValueError(
            "Distribution support and values must be finite and increasing."
        )
    return cast(FloatArray, np.clip(np.cumsum(distribution) * dx, 0.0, 1.0))


def get_dps_percentile(
    dps: float, distribution: FloatArray, support: FloatArray
) -> float:
    """Return the percentile rank of a DPS value in a sampled PDF.

    Parameters
    ----------
    dps
        DPS value whose percentile is requested.
    distribution
        Probability density values sampled over ``support``.
    support
        Increasing DPS values corresponding to the PDF samples.

    Returns
    -------
    float
        Percentile on a 0-to-100 scale.
    """
    cumulative = percentile_cdf(distribution, support)
    index = int(np.abs(support - dps).argmin())
    return float(cumulative[index] * 100)


def observed_rotation_result(
    rotation: "RotationTableResult", distribution: PlayerDpsDistribution
) -> tuple[float, float]:
    """Return filtered observed DPS and its percentile as a fraction."""
    dps = float(rotation.action_dps["amount"].sum())
    percentile = get_dps_percentile(
        dps, distribution.rotation_dps_distribution, distribution.rotation_dps_support
    )
    return dps, percentile / 100
