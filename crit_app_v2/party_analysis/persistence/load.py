"""Reconstruct saved party inputs and load results without triggering player refreshes."""

import logging
import pickle
from dataclasses import dataclass, replace

from crit_app_v2.db.analysis_blobs import load_party_analysis_blob
from crit_app_v2.db.encounter import load_encounter
from crit_app_v2.db.party_analysis import load_party_report
from crit_app_v2.db.player_analysis import load_player_analysis_record
from crit_app_v2.game_data.encounters import get_encounter_spec
from crit_app_v2.party_analysis.calculation.results import PartyAnalysisResult
from crit_app_v2.party_analysis.persistence.prior_analyses import (
    PriorPartyAnalyses,
    PriorPlayerAnalysis,
)
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.persistence.load import (
    SavedPlayerAnalysis,
    load_saved_player_analysis,
    prepare_saved_player_input,
)
from crit_app_v2.player_analysis.preparation.models import PlayerAnalysisInput

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SavedPartyAnalysis:
    """Trusted saved inputs, prior IDs and an optional current result.

    Attributes
    ----------
    prepared
        Reconstructed party, encounter and build inputs.
    prior
        Saved party and player IDs with their recomputation flags.
    result
        Current compact party result, or None when the entire party needs rebuilding.
    """

    prepared: PreparedPartyAnalysis
    prior: PriorPartyAnalyses
    result: PartyAnalysisResult | None


def load_saved_party_analysis(analysis_id: str) -> SavedPartyAnalysis | None:
    """Load a saved party after checking its own and every linked player's flags.

    Parameters
    ----------
    analysis_id
        Canonical party analysis ID.

    Returns
    -------
    SavedPartyAnalysis or None
        Trusted saved party inputs and its current result, or None for an
        unknown ID. A missing result indicates that the caller must schedule
        a complete party recomputation under the existing ID.

    Raises
    ------
    ValueError
        If the linked encounter, players or saved builds are inconsistent.
    """
    record = load_party_report(analysis_id)
    if record is None:
        return None
    encounter = load_encounter(record.report_id, record.fight_id)
    if encounter is None:
        raise ValueError("The saved party encounter is unavailable.")
    spec = get_encounter_spec(encounter.encounter_id)
    if spec is None:
        raise ValueError("The saved party encounter is unsupported.")
    players: list[PlayerAnalysisInput] = []
    matches: dict[int, PriorPlayerAnalysis] = {}
    for player_analysis_id in record.player_analysis_ids:
        player_record = load_player_analysis_record(player_analysis_id)
        if player_record is None or (
            player_record.report_id,
            player_record.fight_id,
            player_record.phase_id,
        ) != (record.report_id, record.fight_id, record.phase_id):
            raise ValueError(
                "A saved player analysis does not match the party encounter."
            )
        entry = prepare_saved_player_input(player_record, encounter)
        players.append(entry)
        matches[entry.player.player_id] = PriorPlayerAnalysis(
            player_analysis_id,
            bool(player_record.redo_rotation_flag or player_record.redo_dps_pdf_flag),
        )
    prepared = PreparedPartyAnalysis(
        encounter=encounter,
        phase_id=record.phase_id,
        encounter_level=spec.level,
        players=tuple(players),
    )
    prior = PriorPartyAnalyses(matches, analysis_id, record.redo_analysis_flag)
    if prior.needs_recompute or any(
        player.needs_recompute for player in matches.values()
    ):
        return SavedPartyAnalysis(prepared, prior, None)

    try:
        result = load_party_analysis_blob(analysis_id)
    except (OSError, ValueError, pickle.UnpicklingError, EOFError) as error:
        logger.warning("Saved party %s requires recomputation: %s", analysis_id, error)
        return SavedPartyAnalysis(prepared, replace(prior, needs_recompute=True), None)
    return SavedPartyAnalysis(prepared, prior, result)


def load_saved_party_member(
    analysis_id: str, player_analysis_id: str
) -> SavedPlayerAnalysis:
    """Load one current party member without independently rebuilding that player.

    Parameters
    ----------
    analysis_id
        Saved parent party analysis ID.
    player_analysis_id
        Selected linked player analysis ID.

    Returns
    -------
    SavedPlayerAnalysis
        Player display data for the selected member.

    Raises
    ------
    ValueError
        If the selection does not belong to a current saved party.
    SavedPlayerAnalysisError
        If the selected player result cannot be loaded.
    """
    party = load_saved_party_analysis(analysis_id)
    if (
        party is None
        or party.result is None
        or player_analysis_id
        not in {entry.analysis_id for entry in party.prior.players.values()}
    ):
        raise ValueError(
            "The selected player does not belong to a current party result."
        )
    player = load_saved_player_analysis(player_analysis_id, allow_recompute=False)
    if player is None:
        raise ValueError("The selected player analysis is unavailable.")
    return player
