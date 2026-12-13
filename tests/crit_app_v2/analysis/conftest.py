"""Shared fixtures for analysis tests."""

import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.analysis.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)
from crit_app_v2.build_providers.models import RoleBuildStatsModel, ValidatedRoleBuild
from crit_app_v2.fflogs_encounters.models import (
    Encounter,
    EncounterPlayer,
    EncounterUrl,
)
from crit_app_v2.game_data import STAT_INPUTS, Job, Role, Stats


def prepared_analysis(role: Role, job: Job) -> PreparedPlayerAnalysis:
    """Build a validated analysis fixture for a selected role and job."""
    player = EncounterPlayer(
        player_name="Tester",
        player_server="Server",
        player_id=21,
        pet_ids=[],
        job=job,
        role=role,
    )
    encounter = Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=2")),
        fight_id_resolved=2,
        encounter_id=93,
        encounter_name="Encounter",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[player],
        limit_break=None,
    )
    stats = RoleBuildStatsModel(
        main_stat=STAT_INPUTS[Stats.MAIN_STAT].lower,
        determination=STAT_INPUTS[Stats.DETERMINATION].lower,
        speed_stat=STAT_INPUTS[Stats.SPEED_STAT].lower,
        critical_hit=STAT_INPUTS[Stats.CRITICAL_HIT].lower,
        direct_hit=STAT_INPUTS[Stats.DIRECT_HIT].lower,
        weapon_damage=STAT_INPUTS[Stats.WEAPON_DAMAGE].lower,
        tenacity=(STAT_INPUTS[Stats.TENACITY].lower if role is Role.TANK else None),
    )
    player_stats = PlayerAnalysisStats(
        job=job,
        build=ValidatedRoleBuild(role=role, stats=stats),
        party_bonus=1.01,
    )
    return PreparedPlayerAnalysis(
        encounter=encounter,
        player_input=PlayerAnalysisInput(player=player, stats=player_stats),
        phase_id=0,
        encounter_level=100,
    )


@pytest.fixture
def make_prepared():
    """Return a factory building a validated analysis for a role and job."""
    return prepared_analysis
