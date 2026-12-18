"""Calculate a player's full-resolution rotation distribution."""

from dataclasses import dataclass

from crit_app_v2.player_analysis.calculation.dps_distribution import (
    JobAnalysisResult,
    trim_job_analysis,
    validate_rotation_result,
)
from crit_app_v2.player_analysis.calculation.rotation_analysis import rotation_analysis
from crit_app_v2.player_analysis.calculation.rotation_table import (
    RotationTableResult,
    build_rotation_table,
)
from crit_app_v2.player_analysis.preparation.helpers import DISCRETIZATION_LEVEL_MAP
from crit_app_v2.player_analysis.preparation.models import PreparedPlayerAnalysis


@dataclass(frozen=True)
class PlayerCalculation:
    """A player rotation and its unreduced calculation for later use or saving."""

    rotation: RotationTableResult
    job_result: JobAnalysisResult


def calculate_player_analysis(
    prepared: PreparedPlayerAnalysis,
    *,
    rotation: RotationTableResult | None = None,
    analysis_time: float | None = None,
    rotation_delta: int = 100,
    rotation_step: float = 0.5,
    action_delta: int | None = None,
    retain_action_moments: bool = False,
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
        Discretization and sampling settings passed to the rotation analyzer.
        Action discretization defaults to the encounter level's player setting.
    retain_action_moments
        Preserve per-action moments for development snapshots.

    Returns
    -------
    PlayerCalculation
        The rotation and full-resolution distributions from the analyzer.
    """
    if rotation is None:
        rotation = build_rotation_table(prepared)
    if analysis_time is None:
        analysis_time = rotation.fight_dps_time
    if action_delta is None:
        action_delta = DISCRETIZATION_LEVEL_MAP[prepared.encounter_level]

    job_result = rotation_analysis(
        prepared,
        rotation.rotation_df,
        analysis_time,
        rotation_delta=rotation_delta,
        rotation_step=rotation_step,
        action_delta=action_delta,
        retain_action_moments=retain_action_moments,
    )
    validate_rotation_result(job_result)
    if not retain_action_moments:
        trim_job_analysis(job_result)
    return PlayerCalculation(rotation=rotation, job_result=job_result)
