"""Load and refresh persisted player analyses for the results page."""

import logging
import traceback
from dataclasses import dataclass

from crit_app.build_providers.models import ValidatedRoleBuild
from crit_app.build_providers.saved_url import saved_build_url
from crit_app.db.analysis_blobs import (
    load_distribution_blob,
    load_rotation_blob,
    save_rotation_blob,
)
from crit_app.db.encounter import load_encounter
from crit_app.db.errors import (
    PlayerAnalysisErrorRecord,
    insert_error_player_analysis,
)
from crit_app.db.player_analysis import (
    PlayerAnalysisRecord,
    load_player_analysis_record,
    unflag_redo_rotation,
    unflag_report_recompute,
)
from crit_app.fflogs_encounters.models import Encounter, EncounterPlayer
from crit_app.game_data import JOB_SPECS, ROLE_SPECS
from crit_app.game_data.encounters import get_encounter_spec
from crit_app.player_analysis.calculation.dps_distribution import (
    PlayerDpsDistribution,
)
from crit_app.player_analysis.calculation.player_calculation import (
    calculate_player_analysis,
)
from crit_app.player_analysis.calculation.rotation_table import (
    RotationTableResult,
    build_rotation_table,
)
from crit_app.player_analysis.persistence.save import save_player_distribution
from crit_app.player_analysis.preparation.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)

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

    Parameters
    ----------
    record
        Saved player analysis record.

    Returns
    -------
    PreparedPlayerAnalysis
        Validated encounter and player inputs.

    Raises
    ------
    ValueError
        If the roster or encounter is missing, ambiguous, or unsupported.
    """
    encounter = load_encounter(record.report_id, record.fight_id)
    if encounter is None:
        raise ValueError("The saved encounter is unavailable.")
    spec = get_encounter_spec(encounter.encounter_id)
    if spec is None:
        raise ValueError("The saved encounter is not supported.")
    return PreparedPlayerAnalysis(
        encounter=encounter,
        player_input=prepare_saved_player_input(record, encounter),
        phase_id=record.phase_id,
        encounter_level=spec.level,
    )


def prepare_saved_player_input(
    record: PlayerAnalysisRecord, encounter: Encounter
) -> PlayerAnalysisInput:
    """Reconstruct a saved player's validated build from trusted encounter data.

    Parameters
    ----------
    record
        Saved player analysis record for this encounter.
    encounter
        Trusted encounter roster corresponding to the report and fight.

    Returns
    -------
    PlayerAnalysisInput
        Matched player and validated build, including its saved party bonus.

    Raises
    ------
    ValueError
        If the saved player is missing or ambiguous in the roster.
    """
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
    return PlayerAnalysisInput(player=player, stats=stats)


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


def load_saved_player_analysis(
    analysis_id: str, *, allow_recompute: bool = True
) -> SavedPlayerAnalysis | None:
    """Load an analysis, rebuilding only flagged blobs under the same ID.

    A flag is cleared only after its blob is successfully replaced. When both
    flags are set, the distribution uses the newly rebuilt rotation. Flagged
    blobs are never read, so legacy formats do not require deserialization.

    Parameters
    ----------
    analysis_id
        Canonical saved player analysis ID.
    allow_recompute
        Whether flagged player results may be rebuilt. Disable this when
        displaying a party member, since the party owns recomputation.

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
    return load_player_results(record, allow_recompute=allow_recompute)


def load_player_results(
    record: PlayerAnalysisRecord, *, allow_recompute: bool = True
) -> SavedPlayerAnalysis:
    """Load results for a trusted record, raising SavedPlayerAnalysisError on blob failure."""
    analysis_id = record.analysis_id
    if not allow_recompute and (record.redo_rotation_flag or record.redo_dps_pdf_flag):
        raise SavedPlayerAnalysisError(logged=False)
    prepared = prepare_saved_player_analysis(record)
    try:
        if record.redo_rotation_flag:
            rotation = build_rotation_table(prepared)
            save_rotation_blob(analysis_id, rotation)
            unflag_redo_rotation(analysis_id)
        else:
            rotation = load_rotation_blob(analysis_id)

        if record.redo_dps_pdf_flag:
            calculation = calculate_player_analysis(prepared, rotation=rotation)
            distribution = save_player_distribution(analysis_id, calculation)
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
