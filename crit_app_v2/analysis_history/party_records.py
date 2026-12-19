"""History summaries for completed parties and their linked player results."""

import logging
import pickle
from dataclasses import dataclass
from datetime import datetime

from crit_app_v2.analysis_history.models import AnalysisScope, HistoryRecord
from crit_app_v2.analysis_history.records import encounter_history_label
from crit_app_v2.db.analysis_blobs import load_distribution_blob, load_rotation_blob
from crit_app_v2.game_data import Job
from crit_app_v2.party_analysis.persistence.load import (
    SavedPartyAnalysis,
    load_saved_party_analysis,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    observed_rotation_result,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PartyHistoryMember:
    """A linked player and their saved percentile, when current and available."""

    analysis_id: str
    player_name: str
    job: Job
    percentile: float | None


def build_party_history_record(
    saved: SavedPartyAnalysis, analysis_datetime: datetime
) -> HistoryRecord:
    """Build a history entry from a completed, persisted party.

    The fight timestamp comes from a linked player's saved rotation. Raises
    ValueError if the party is incomplete, or propagates blob loading errors.
    """
    analysis_id = saved.prior.party_analysis_id
    if saved.result is None or analysis_id is None:
        raise ValueError("Party results are unavailable.")
    prepared = saved.prepared
    first_player_id = prepared.players[0].player.player_id
    first_analysis_id = saved.prior.players[first_player_id].analysis_id
    if first_analysis_id is None:
        raise ValueError("A saved party member is unavailable.")
    rotation = load_rotation_blob(first_analysis_id)
    return HistoryRecord(
        analysis_id=analysis_id,
        scope=AnalysisScope.PARTY,
        analysis_datetime=analysis_datetime,
        log_datetime=datetime.fromtimestamp(rotation.fight_start_time / 1000),
        encounter_short_name=encounter_history_label(
            prepared.encounter.encounter_id, prepared.phase_id
        ),
        kill_time=saved.result.fight_duration,
        job="",
        player_name="",
        percentile=min(max(saved.result.percentile, 0.0), 1.0),
        party_size=len(prepared.players),
    )


def load_party_history_members(
    analysis_id: str,
) -> tuple[PartyHistoryMember, ...] | None:
    """Load linked roster entries and current player percentiles on demand.

    Return None for an unknown party. Saved parties awaiting recomputation still
    expose their player links, but their obsolete result blobs are not read.
    Unavailable individual results leave the member's percentile empty.
    """
    saved = load_saved_party_analysis(analysis_id)
    if saved is None:
        return None
    members: list[PartyHistoryMember] = []
    for entry in saved.prepared.players:
        player = entry.player
        member_id = saved.prior.players[player.player_id].analysis_id
        if member_id is None:
            raise ValueError("A saved party member is unavailable.")
        percentile = None
        if saved.result is not None:
            try:
                rotation = load_rotation_blob(member_id)
                distribution = load_distribution_blob(member_id)
                _, value = observed_rotation_result(rotation, distribution)
                percentile = min(max(value, 0.0), 1.0)
            except (
                OSError,
                ValueError,
                pickle.UnpicklingError,
                EOFError,
                KeyError,
                AttributeError,
            ):
                logger.warning(
                    "History percentile unavailable for player %s", member_id
                )
        members.append(
            PartyHistoryMember(member_id, player.player_name, player.job, percentile)
        )
    return tuple(members)
