"""Look up prior results for a completely prepared party."""

from dataclasses import dataclass

from crit_app_v2.db.party_analysis import check_prior_party_analysis_via_player_analyses
from crit_app_v2.db.player_analysis import search_prior_player_analyses
from crit_app_v2.game_data import JOB_SPECS
from crit_app_v2.party_analysis.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.preparation.models import PreparedPlayerAnalysis


@dataclass(frozen=True)
class PriorPlayerAnalysis:
    """One prepared player and any matching saved analysis."""

    prepared: PreparedPlayerAnalysis
    analysis_id: str | None
    needs_recompute: bool


@dataclass(frozen=True)
class PriorPartyAnalyses:
    """Prepared inputs with matching player and party analysis identifiers."""

    party: PreparedPartyAnalysis
    players: tuple[PriorPlayerAnalysis, ...]
    party_analysis_id: str | None
    needs_recompute: bool


def find_prior_party_analyses(party: PreparedPartyAnalysis) -> PriorPartyAnalyses:
    """Find matching player results and, if complete, an exact prior party.

    Provider links do not affect calculation identity. Recompute flags are
    reported to the caller without loading or recalculating any results.
    """
    players = []
    for prepared in party.player_analyses():
        player = prepared.player_input.player
        stats = prepared.player_input.stats
        analysis_id, needs_recompute = search_prior_player_analyses(
            prepared.encounter.encounter_url.report_id,
            prepared.encounter.fight_id_resolved,
            prepared.phase_id,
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
        players.append(PriorPlayerAnalysis(prepared, analysis_id, needs_recompute))
    ids = [item.analysis_id for item in players if item.analysis_id is not None]
    party_id, redo = (
        check_prior_party_analysis_via_player_analyses(ids)
        if len(ids) == len(players)
        else (None, 0)
    )
    return PriorPartyAnalyses(party, tuple(players), party_id, bool(redo))
