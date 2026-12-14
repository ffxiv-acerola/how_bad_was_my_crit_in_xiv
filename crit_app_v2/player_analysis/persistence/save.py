"""Compact and persist completed player calculations for display."""

from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from crit_app_v2.db.analysis_blobs import (
    save_distribution_blob,
    save_player_analysis_blobs,
)
from crit_app_v2.db.player_analysis import (
    PlayerAnalysisCreationRecord,
    PlayerAnalysisRecord,
    PlayerBuildReference,
    save_player_analysis_if_new,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    PlayerDpsDistribution,
    observed_rotation_result,
)
from crit_app_v2.player_analysis.calculation.player_calculation import PlayerCalculation
from crit_app_v2.player_analysis.preparation.models import PreparedPlayerAnalysis


@dataclass(frozen=True)
class PlayerSaveOutcome:
    """Canonical analysis ID and display metadata for a newly published result."""

    analysis_id: str
    created: bool
    percentile: float


def _compact_for_display(calculation: PlayerCalculation) -> PlayerDpsDistribution:
    """Compact a full rotation whose distribution is in active-time DPS units."""
    active_time = calculation.rotation.fight_dps_time
    if calculation.job_result.t != active_time:
        raise ValueError(
            "Saving player results requires a distribution in active-time DPS units."
        )
    return PlayerDpsDistribution.from_job_analysis(calculation.job_result, active_time)


def save_player_distribution(
    analysis_id: str, calculation: PlayerCalculation
) -> PlayerDpsDistribution:
    """Compact and replace the display distribution for an existing player ID."""
    distribution = _compact_for_display(calculation)
    save_distribution_blob(analysis_id, distribution)
    return distribution


def save_completed_player_analysis(
    prepared: PreparedPlayerAnalysis,
    calculation: PlayerCalculation,
    creation_time: datetime,
    build_reference: PlayerBuildReference,
) -> PlayerSaveOutcome:
    """Publish a display result for a completed player calculation.

    Parameters
    ----------
    prepared
        Validated inputs used to produce the calculation.
    calculation
        Full player calculation normalized to active DPS time.
    creation_time
        Timestamp to persist if a new analysis is published.
    build_reference
        Provider metadata associated with the submitted build.

    Returns
    -------
    PlayerSaveOutcome
        The published ID, or the existing ID if another request saved a match.
        The percentile describes the supplied calculation.
    """
    rotation = calculation.rotation
    distribution = _compact_for_display(calculation)
    _, percentile = observed_rotation_result(rotation, distribution)

    analysis_id = str(uuid4())
    record = PlayerAnalysisRecord.from_prepared(
        prepared,
        analysis_id,
        rotation.fight_name,
        distribution.active_dps_t,
        build_reference,
    )
    save_player_analysis_blobs(analysis_id, rotation, distribution)
    saved_id = save_player_analysis_if_new(
        record,
        PlayerAnalysisCreationRecord(
            analysis_id=analysis_id, creation_ts=creation_time
        ),
    )
    return PlayerSaveOutcome(saved_id, saved_id == analysis_id, percentile)
