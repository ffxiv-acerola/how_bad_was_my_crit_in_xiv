"""Load and refresh persisted player analyses for the results page."""

import logging
import traceback
from dataclasses import dataclass

from crit_app_v2.analysis.dps_distribution import PlayerDpsDistribution
from crit_app_v2.analysis.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)
from crit_app_v2.analysis.player_analysis import DISCRETIZATION_LEVEL_MAP
from crit_app_v2.analysis.rotation_analysis import rotation_analysis
from crit_app_v2.analysis.rotation_table import (
    RotationTableResult,
    build_rotation_table,
)
from crit_app_v2.build_providers.models import ValidatedRoleBuild
from crit_app_v2.build_providers.saved_url import saved_build_url
from crit_app_v2.db.analysis_blobs import (
    load_distribution_blob,
    load_rotation_blob,
    save_distribution_blob,
    save_rotation_blob,
)
from crit_app_v2.db.encounter import load_encounter
from crit_app_v2.db.errors import (
    PlayerAnalysisErrorRecord,
    insert_error_player_analysis,
)
from crit_app_v2.db.player_analysis import (
    PlayerAnalysisRecord,
    load_player_analysis_record,
    unflag_redo_rotation,
    unflag_report_recompute,
)
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer
from crit_app_v2.game_data import JOB_SPECS, ROLE_SPECS
from crit_app_v2.game_data.encounters import get_encounter_spec

logger = logging.getLogger(__name__)


class SavedPlayerAnalysisError(Exception):
    """A saved analysis failed, with the error-recording outcome."""

    logged: bool

    def __init__(self, *, logged: bool) -> None:
        """Store whether the failure was recorded."""
        super().__init__("Unable to load saved player analysis.")
        self.logged = logged


@dataclass(frozen=True)
class SavedJobBuild:
    """Role build and reconstructed provider URL shown for a saved analysis."""

    role_build: ValidatedRoleBuild
    job_build_url: str


@dataclass(frozen=True)
class SavedEncounterSelection:
    """FFLogs encounter and the selected phase and player."""

    encounter: Encounter
    phase_id: int
    player: EncounterPlayer


@dataclass(frozen=True)
class SavedPlayerAnalysis:
    """Saved page contexts and the result blobs used by visualizations."""

    job_build: SavedJobBuild
    encounter_selection: SavedEncounterSelection
    rotation: RotationTableResult
    distribution: PlayerDpsDistribution


def prepare_saved_player_analysis(
    record: PlayerAnalysisRecord,
) -> PreparedPlayerAnalysis:
    """Reconstruct validated analysis inputs from a report and its stored roster.

    Raises
    ------
    ValueError
        If the roster or encounter is missing, ambiguous, or unsupported.
    """
    encounter = load_encounter(record.report_id, record.fight_id)
    if encounter is None:
        raise ValueError("The saved encounter is unavailable.")
    matches = [
        player
        for player in encounter.players
        if player.player_id == record.player_id
        and JOB_SPECS[player.job].fflogs_name == record.job
    ]
    if len(matches) != 1:
        raise ValueError(
            "The saved player is missing or ambiguous in the encounter roster."
        )
    player = matches[0]
    spec = get_encounter_spec(encounter.encounter_id)
    if spec is None:
        raise ValueError("The saved encounter is not supported.")
    stats = PlayerAnalysisStats.model_validate(
        {
            "job": player.job,
            "party_bonus": record.party_bonus,
            "build": {
                "role": player.role,
                "stats": {
                    "main_stat": record.main_stat_pre_bonus,
                    "determination": record.determination,
                    "speed_stat": record.speed,
                    "critical_hit": record.critical_hit,
                    "direct_hit": record.direct_hit,
                    "weapon_damage": record.weapon_damage,
                    "tenacity": record.secondary_stat_pre_bonus
                    if ROLE_SPECS[player.role].requires_tenacity
                    else None,
                },
            },
        }
    )
    return PreparedPlayerAnalysis(
        encounter=encounter,
        player_input=PlayerAnalysisInput(player=player, stats=stats),
        phase_id=record.phase_id,
        encounter_level=spec.level,
    )


def _log_recompute_error(
    record: PlayerAnalysisRecord, prepared: PreparedPlayerAnalysis, error: Exception
) -> bool:
    """Record a recomputation failure and report whether recording succeeded."""
    try:
        insert_error_player_analysis(
            PlayerAnalysisErrorRecord(
                report_id=record.report_id,
                fight_id=record.fight_id,
                player_id=prepared.player_input.player.player_id,
                encounter_id=prepared.encounter.encounter_id,
                encounter_name=record.encounter_name,
                phase_id=record.phase_id,
                job=record.job,
                player_name=prepared.player_input.player.player_name,
                main_stat_pre_bonus=record.main_stat_pre_bonus,
                main_stat=record.main_stat,
                main_stat_type=record.main_stat_type,
                secondary_stat_pre_bonus=record.secondary_stat_pre_bonus,
                secondary_stat=record.secondary_stat,
                secondary_stat_type=record.secondary_stat_type,
                determination=record.determination,
                speed=record.speed,
                critical_hit=record.critical_hit,
                direct_hit=record.direct_hit,
                weapon_damage=record.weapon_damage,
                delay=record.delay,
                medication_amount=record.medication_amount,
                party_bonus=record.party_bonus,
                error_message=str(error),
                traceback=traceback.format_exc(),
            )
        )
    except Exception:
        logger.exception("Unable to record saved analysis recomputation failure")
        return False
    return True


def load_saved_player_analysis(analysis_id: str) -> SavedPlayerAnalysis | None:
    """Load an analysis, rebuilding only flagged blobs under the same ID.

    A flag is cleared only after its blob is successfully replaced. When both
    flags are set, the distribution uses the newly rebuilt rotation. Flagged
    blobs are never read, so legacy formats do not require deserialization.

    Returns
    -------
    SavedPlayerAnalysis or None
        The loaded result, or ``None`` for an unknown analysis ID.

    Raises
    ------
    SavedPlayerAnalysisError
        If loading or recomputing a result blob fails.
    """
    record = load_player_analysis_record(analysis_id)
    if record is None:
        return None
    prepared = prepare_saved_player_analysis(record)
    try:
        if record.redo_rotation_flag:
            rotation = build_rotation_table(prepared)
            save_rotation_blob(analysis_id, rotation)
            unflag_redo_rotation(analysis_id)
        else:
            rotation = load_rotation_blob(analysis_id)

        if record.redo_dps_pdf_flag:
            job_result = rotation_analysis(
                prepared,
                rotation.rotation_df,
                rotation.fight_dps_time,
                action_delta=DISCRETIZATION_LEVEL_MAP[prepared.encounter_level],
            )
            distribution = PlayerDpsDistribution.from_job_analysis(
                job_result, rotation.fight_dps_time
            )
            save_distribution_blob(analysis_id, distribution)
            unflag_report_recompute(analysis_id)
        else:
            distribution = load_distribution_blob(analysis_id)
    except Exception as error:
        logged = _log_recompute_error(record, prepared, error)
        raise SavedPlayerAnalysisError(logged=logged) from error
    return SavedPlayerAnalysis(
        job_build=SavedJobBuild(
            role_build=prepared.player_input.stats.build,
            job_build_url=saved_build_url(
                record.job_build_id,
                record.job_build_provider,
                record.job_build_url,
                record.job_build_index,
            ),
        ),
        encounter_selection=SavedEncounterSelection(
            encounter=prepared.encounter,
            phase_id=prepared.phase_id,
            player=prepared.player_input.player,
        ),
        rotation=rotation,
        distribution=distribution,
    )
