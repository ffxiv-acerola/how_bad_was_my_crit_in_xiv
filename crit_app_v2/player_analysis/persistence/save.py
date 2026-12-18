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
    flag_player_recompute,
    load_player_analysis_record,
    save_player_analysis_if_new,
    update_report_table,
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
    distribution = _compact_for_display(calculation)
    return _publish_player_analysis(
        prepared, calculation, distribution, creation_time, build_reference
    )


def _publish_player_analysis(
    prepared: PreparedPlayerAnalysis,
    calculation: PlayerCalculation,
    distribution: PlayerDpsDistribution,
    creation_time: datetime,
    build_reference: PlayerBuildReference,
) -> PlayerSaveOutcome:
    """Publish an already compact player result using its canonical ID.

    Parameters
    ----------
    prepared
        Validated player inputs used to produce the result.
    calculation
        Completed player calculation containing the rotation table.
    distribution
        Compact player distribution normalized to active DPS time.
    creation_time
        Timestamp to persist for a newly published analysis.
    build_reference
        Provider metadata for the player build.

    Returns
    -------
    PlayerSaveOutcome
        The canonical player analysis ID and computed display percentile.

    Raises
    ------
    OSError
        If writing the player blobs fails.
    sqlite3.Error
        If the analysis and creation records cannot be saved.
    """
    rotation = calculation.rotation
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


def save_party_player_analysis(
    prepared: PreparedPlayerAnalysis,
    calculation: PlayerCalculation,
    creation_time: datetime,
    *,
    existing_analysis_id: str | None = None,
) -> PlayerSaveOutcome:
    """Convert total damage to active-time DPS when publishing a party member.

    An existing ID is replaced while retaining its build provenance and creation
    time. The redo flags remain set if saving either replacement blob fails.

    Parameters
    ----------
    prepared
        Validated player inputs used to produce the calculation.
    calculation
        Full-resolution player result calculated in total-damage units.
    creation_time
        Timestamp to store for a newly published player analysis.
    existing_analysis_id
        ID to refresh, or None to publish or reuse a matching analysis.

    Returns
    -------
    PlayerSaveOutcome
        Canonical player ID, creation status and observed DPS percentile.

    Raises
    ------
    ValueError
        If the calculation is invalid or a prior analysis ID no longer exists.
    OSError
        If saving the rotation or distribution blob fails.
    sqlite3.Error
        If publishing the analysis record fails.
    """
    active_time = calculation.rotation.fight_dps_time
    if calculation.job_result.t != 1:
        raise ValueError(
            "Party player results must be calculated in total-damage units."
        )
    distribution = PlayerDpsDistribution.from_job_analysis(
        calculation.job_result, active_time, analysis_time=active_time
    )
    if existing_analysis_id is None:
        return _publish_player_analysis(
            prepared, calculation, distribution, creation_time, PlayerBuildReference()
        )

    previous = load_player_analysis_record(existing_analysis_id)
    if previous is None:
        raise ValueError("Prior player analysis no longer exists.")
    reference = PlayerBuildReference(
        previous.job_build_provider,
        previous.job_build_url,
        previous.job_build_id,
        previous.job_build_index,
    )
    record = PlayerAnalysisRecord.from_prepared(
        prepared,
        existing_analysis_id,
        calculation.rotation.fight_name,
        active_time,
        reference,
    )
    _, percentile = observed_rotation_result(calculation.rotation, distribution)
    flag_player_recompute(existing_analysis_id)
    save_player_analysis_blobs(existing_analysis_id, calculation.rotation, distribution)
    update_report_table(record)
    return PlayerSaveOutcome(existing_analysis_id, False, percentile)
