"""Publish a completed party and its player display results."""

from datetime import datetime
from time import perf_counter

from crit_app_v2.db.analysis_blobs import save_party_analysis_blob
from crit_app_v2.db.party_analysis import flag_party_report_recompute, save_party_report
from crit_app_v2.party_analysis.calculation.results import (
    PartyAnalysisResult,
    PartyCalculation,
)
from crit_app_v2.party_analysis.diagnostics import PartyDiagnostics
from crit_app_v2.party_analysis.persistence.prior_analyses import PriorPartyAnalyses
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.persistence.save import save_party_player_analysis


def save_party_analysis(
    party: PreparedPartyAnalysis,
    calculation: PartyCalculation,
    prior: PriorPartyAnalyses,
    diagnostics: PartyDiagnostics,
) -> PartyAnalysisResult:
    """Save compact player and party results, publishing the party row last.

    A prior party being rebuilt retains its ID and all linked player IDs. For a
    new party, already valid matching player display results are reused.

    Parameters
    ----------
    party
        Validated party inputs used to produce the calculation.
    calculation
        Full-resolution player and party damage distributions.
    prior
        Previously matched party and player IDs and recomputation flags.
    diagnostics
        Logging context containing the canonical party ID and run ID.

    Returns
    -------
    PartyAnalysisResult
        The compact party result written to blob storage.

    Raises
    ------
    ValueError
        If a distribution cannot be compacted or a prior result is invalid.
    OSError
        If writing a player or party blob fails.
    sqlite3.Error
        If updating the analysis records fails.
    """
    start = perf_counter()
    compact = calculation.result.compact()
    party_id = diagnostics.party_analysis_id
    if prior.party_analysis_id is not None:
        flag_party_report_recompute(party_id)

    creation_time = datetime.now()
    player_ids = []
    for prepared in party.player_analyses():
        player_id = prepared.player_input.player.player_id
        previous = prior.players[player_id]
        if (
            previous.analysis_id is not None
            and not previous.needs_recompute
            and prior.party_analysis_id is None
        ):
            player_ids.append(previous.analysis_id)
            diagnostics.emit(
                "player_save_reused",
                player_id=player_id,
                player_analysis_id=previous.analysis_id,
            )
            continue
        player_start = perf_counter()
        try:
            outcome = save_party_player_analysis(
                prepared,
                calculation.players[player_id],
                creation_time,
                existing_analysis_id=previous.analysis_id,
            )
        except Exception as error:
            diagnostics.emit(
                "player_save_failed",
                player_id=player_id,
                player_analysis_id=previous.analysis_id,
                error=str(error),
            )
            raise
        player_ids.append(outcome.analysis_id)
        diagnostics.emit(
            "player_saved",
            player_id=player_id,
            player_analysis_id=outcome.analysis_id,
            elapsed_seconds=perf_counter() - player_start,
        )

    save_party_analysis_blob(party_id, compact)
    save_party_report(
        party_id,
        party.encounter.encounter_url.report_id,
        party.encounter.fight_id_resolved,
        party.phase_id,
        player_ids,
    )
    diagnostics.emit(
        "party_saved",
        elapsed_seconds=perf_counter() - start,
        player_analysis_ids=player_ids,
    )
    return compact
