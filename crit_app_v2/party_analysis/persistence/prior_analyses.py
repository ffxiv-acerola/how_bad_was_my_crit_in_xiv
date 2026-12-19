"""Look up prior results for a completely prepared party."""

from dataclasses import dataclass

from crit_app_v2.db.party_analysis import check_prior_party_analysis_via_player_analyses
from crit_app_v2.db.player_analysis import search_prior_player_analyses
from crit_app_v2.game_data import JOB_SPECS
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis


@dataclass(frozen=True)
class PriorPlayerAnalysis:
    """Saved match and redo status for one player."""

    analysis_id: str | None
    needs_recompute: bool


@dataclass(frozen=True)
class PriorPartyAnalyses:
    """Saved player matches keyed by roster ID and an optional party match."""

    players: dict[int, PriorPlayerAnalysis]
    party_analysis_id: str | None
    needs_recompute: bool


def find_prior_party_analyses(party: PreparedPartyAnalysis) -> PriorPartyAnalyses:
    """Find matching player results and, if complete, an exact prior party.

    Provider links do not affect calculation identity. Recompute flags are
    reported to the caller without loading or recalculating any results.
    """
    players: dict[int, PriorPlayerAnalysis] = {}
    for entry in party.players:
        player = entry.player
        stats = entry.stats
        analysis_id, needs_recompute = search_prior_player_analyses(
            party.encounter.encounter_url.report_id,
            party.encounter.fight_id_resolved,
            party.phase_id,
            JOB_SPECS[player.job].fflogs_name,
            player.player_id,
            stats.main_stat_pre_bonus,
            stats.secondary_stat_pre_bonus,
            stats.determination,
            stats.speed_stat,
            stats.critical_hit,
            stats.direct_hit,
            stats.weapon_damage,
            stats.delay,
            stats.party_bonus,
        )
        players[player.player_id] = PriorPlayerAnalysis(analysis_id, needs_recompute)
    ids = [
        item.analysis_id for item in players.values() if item.analysis_id is not None
    ]
    party_id, redo = (
        check_prior_party_analysis_via_player_analyses(ids)
        if len(ids) == len(players)
        else (None, 0)
    )
    return PriorPartyAnalyses(players, party_id, bool(redo))
