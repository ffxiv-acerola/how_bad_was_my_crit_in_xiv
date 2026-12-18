"""Calculate a player's full-resolution rotation distribution."""

from dataclasses import dataclass

from crit_app_v2.player_analysis.calculation.dps_distribution import (
    JobAnalysisResult,
    prepare_rotation_result,
    trim_action_distributions,
)
from crit_app_v2.player_analysis.calculation.rotation_analysis import rotation_analysis
from crit_app_v2.player_analysis.calculation.rotation_table import (
    RotationTableResult,
    build_rotation_table,
)
from crit_app_v2.player_analysis.preparation.models import PreparedPlayerAnalysis


@dataclass(frozen=True)
class PlayerCalculation:
    """A player rotation and its unreduced calculation for later use or saving.

    Attributes
    ----------
    rotation
        Player rotation table and filtered observed action data.
    job_result
        Full-resolution analyzer result with trimmed distribution tails.
    rotation_points_before_trim
        Number of points on the original rotation PDF grid.
    discarded_probability_mass
        Fraction of positive discrete mass removed by rotation tail trimming.
    """

    rotation: RotationTableResult
    job_result: JobAnalysisResult
    rotation_points_before_trim: int = 0
    discarded_probability_mass: float = 0.0


def calculate_player_analysis(
    prepared: PreparedPlayerAnalysis,
    *,
    rotation: RotationTableResult | None = None,
    analysis_time: float | None = None,
    rotation_delta: int | None = None,
    rotation_step: float | None = None,
    action_delta: int | None = None,
) -> PlayerCalculation:
    """Calculate a full player rotation without compacting its distributions.

    Parameters
    ----------
    prepared
        Validated player, build, and encounter context.
    rotation
        Existing rotation for the same context, or None to fetch events.
    analysis_time
        Normalization duration in seconds. Defaults to the rotation's active
        DPS time. Set to 1 for a distribution in total damage.
    rotation_delta, rotation_step, action_delta
        Optional discretization and sampling overrides for the rotation analyzer.
        Omitted values use the encounter level's player calculation settings.

    Returns
    -------
    PlayerCalculation
        The rotation and full-resolution distributions from the analyzer.
    """
    if rotation is None:
        rotation = build_rotation_table(prepared)
    if analysis_time is None:
        analysis_time = rotation.fight_dps_time
    job_result = rotation_analysis(
        prepared,
        rotation.rotation_df,
        analysis_time,
        rotation_delta=rotation_delta,
        rotation_step=rotation_step,
        action_delta=action_delta,
    )
    original_points = len(job_result.rotation_dps_support)
    discarded_mass = prepare_rotation_result(job_result)
    trim_action_distributions(job_result)
    return PlayerCalculation(rotation, job_result, original_points, discarded_mass)
