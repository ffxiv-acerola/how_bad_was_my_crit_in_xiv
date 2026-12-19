"""Execute an entire prepared party analysis, including cache lookup and saving."""

import logging
import pickle
import traceback
from dataclasses import dataclass, replace
from time import perf_counter
from uuid import uuid4

from crit_app_v2.db.analysis_blobs import (
    load_distribution_blob,
    load_party_analysis_blob,
    load_rotation_blob,
)
from crit_app_v2.db.errors import record_party_analysis_failure
from crit_app_v2.party_analysis.calculation.party_calculation import (
    ProgressCallback,
    calculate_party_analysis,
)
from crit_app_v2.party_analysis.diagnostics import PartyDiagnostics
from crit_app_v2.party_analysis.persistence.prior_analyses import PriorPartyAnalyses
from crit_app_v2.party_analysis.persistence.save import save_party_analysis
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.calculation.rotation_table import RotationTableResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PartyRunOutcome:
    """Small completion metadata for the page and progress poller.

    Attributes
    ----------
    analysis_id
        Canonical ID of the saved party result.
    percentile
        Observed party damage percentile as a fraction.
    kill_time_count
        Number of available shortened-fight results.
    reused
        Whether the result was loaded from an existing completed party.
    """

    analysis_id: str
    percentile: float
    kill_time_count: int
    reused: bool


def run_party_analysis(
    party: PreparedPartyAnalysis,
    prior: PriorPartyAnalyses,
    on_progress: ProgressCallback,
    *,
    run_id: str,
) -> PartyRunOutcome:
    """Reuse a complete party or calculate and persist its entire result.

    Parameters
    ----------
    party
        Validated encounter and player inputs for the analysis.
    prior
        Matching player and party IDs, with their recomputation flags.
    on_progress
        Callback receiving the completed player count, stage description and
        optional active player ID.
    run_id
        Unique execution identifier used for diagnostic logging.

    Returns
    -------
    PartyRunOutcome
        Metadata for the reused or newly persisted party result.

    Raises
    ------
    ValueError
        If the party has fewer than four players or a calculation is invalid.
    FFLogsError
        If loading Limit Break events fails.
    OSError
        If the completed analysis cannot be persisted to blob storage.

    Notes
    -----
    Other calculation and persistence errors propagate to the caller after
    diagnostic logging and an attempt to record the failure.
    """
    party_id = prior.party_analysis_id or str(uuid4())
    encounter = party.encounter
    diagnostics = PartyDiagnostics(
        party_id,
        run_id,
        encounter.encounter_url.report_id,
        encounter.fight_id_resolved,
        encounter.encounter_id,
        party.phase_id,
    )
    started = perf_counter()
    stage = "prior_lookup"
    diagnostics.emit(
        "run_started",
        encounter_level=party.encounter_level,
        player_ids=[entry.player.player_id for entry in party.players],
        prior_party_id=prior.party_analysis_id,
        party_redo=prior.needs_recompute,
        player_redo_ids=[
            pid for pid, previous in prior.players.items() if previous.needs_recompute
        ],
    )
    try:
        if (
            prior.party_analysis_id
            and not prior.needs_recompute
            and not any(previous.needs_recompute for previous in prior.players.values())
        ):
            try:
                saved = load_party_analysis_blob(party_id)
            except (OSError, ValueError, pickle.UnpicklingError, EOFError) as error:
                diagnostics.emit("prior_party_unavailable", error=str(error))
            else:
                diagnostics.emit("run_reused", elapsed_seconds=perf_counter() - started)
                return PartyRunOutcome(
                    party_id, saved.percentile, len(saved.kill_probabilities), True
                )

        # The current party-report schema reserves four required player slots.
        if len(party.players) < 4:
            raise ValueError("A saved party analysis requires at least four players.")

        stage = "rotation_reuse"
        rotations: dict[int, RotationTableResult] = {}
        if prior.party_analysis_id is None:
            player_matches = dict(prior.players)
            for player_id, previous in prior.players.items():
                if previous.analysis_id is None or previous.needs_recompute:
                    continue
                try:
                    rotations[player_id] = load_rotation_blob(previous.analysis_id)
                    _ = load_distribution_blob(previous.analysis_id)
                except (OSError, ValueError, pickle.UnpicklingError, EOFError) as error:
                    diagnostics.emit(
                        "prior_player_result_unavailable",
                        player_id=player_id,
                        error=str(error),
                    )
                    player_matches[player_id] = replace(previous, needs_recompute=True)
            prior = replace(prior, players=player_matches)

        stage = "calculation"
        calculation = calculate_party_analysis(
            party, diagnostics, on_progress, existing_rotations=rotations
        )
        stage = "persistence"
        on_progress(len(party.players), "Saving party analysis", None)
        result = save_party_analysis(party, calculation, prior, diagnostics)
        diagnostics.emit("run_completed", elapsed_seconds=perf_counter() - started)
        return PartyRunOutcome(
            party_id, result.percentile, len(result.kill_probabilities), False
        )
    except Exception as error:
        diagnostics.emit(
            "run_failed",
            failed_stage=stage,
            elapsed_seconds=perf_counter() - started,
            error=str(error),
        )
        logger.exception("Party analysis %s failed during %s", party_id, stage)
        try:
            record_party_analysis_failure(
                party, f"{stage}: {error}", traceback.format_exc()
            )
        except Exception:
            logger.exception("Unable to record party analysis failure for %s", party_id)
        raise
