"""Tests for validated models composing analysis inputs."""

from dataclasses import replace

import pytest
from pydantic import AnyHttpUrl, ValidationError

import crit_app_v2.player_analysis.preparation.models as analysis_models
from crit_app_v2.build_providers.models import RoleBuildStatsModel, ValidatedRoleBuild
from crit_app_v2.fflogs_encounters.models import (
    Encounter,
    EncounterPlayer,
    EncounterUrl,
)
from crit_app_v2.game_data import JOB_SPECS, STAT_INPUTS, Job, Role, Stats
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.preparation.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)


def _validated_build(role: Role) -> ValidatedRoleBuild:
    """Return a complete role build using canonical lower-bound stats."""
    stats = RoleBuildStatsModel(
        main_stat=STAT_INPUTS[Stats.MAIN_STAT].lower,
        determination=STAT_INPUTS[Stats.DETERMINATION].lower,
        speed_stat=STAT_INPUTS[Stats.SPEED_STAT].lower,
        critical_hit=STAT_INPUTS[Stats.CRITICAL_HIT].lower,
        direct_hit=STAT_INPUTS[Stats.DIRECT_HIT].lower,
        weapon_damage=STAT_INPUTS[Stats.WEAPON_DAMAGE].lower,
        tenacity=(STAT_INPUTS[Stats.TENACITY].lower if role is Role.TANK else None),
    )
    return ValidatedRoleBuild(role=role, stats=stats)


def _encounter() -> Encounter:
    """Build an encounter fixture with one Tank player."""
    player = EncounterPlayer(
        player_name="Player",
        player_server="Test Server",
        player_id=12,
        pet_ids=[],
        job=Job.WARRIOR,
        role=Role.TANK,
    )
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[player],
        limit_break=None,
    )


def test_tank_analysis_stats_keep_flat_derived_accessors() -> None:
    """Derive main stat, Tenacity metadata, and delay from validated inputs."""
    stats = PlayerAnalysisStats(
        job=Job.WARRIOR,
        build=_validated_build(Role.TANK),
        party_bonus=1.03,
    )

    assert stats.role is Role.TANK
    assert stats.main_stat == int(stats.main_stat_pre_bonus * 1.03)
    assert stats.main_stat_type == "strength"
    assert stats.secondary_stat_pre_bonus == stats.tenacity
    assert stats.secondary_stat == stats.tenacity
    assert stats.secondary_stat_type == "tenacity"
    assert stats.delay == JOB_SPECS[Job.WARRIOR].weapon_delay


@pytest.mark.parametrize(
    ("job", "role"),
    [
        (Job.WHITE_MAGE, Role.HEALER),
        (Job.SCHOLAR, Role.HEALER),
        (Job.ASTROLOGIAN, Role.HEALER),
        (Job.SAGE, Role.HEALER),
        (Job.BLACK_MAGE, Role.MAGICAL_RANGED),
        (Job.SUMMONER, Role.MAGICAL_RANGED),
        (Job.RED_MAGE, Role.MAGICAL_RANGED),
        (Job.PICTOMANCER, Role.MAGICAL_RANGED),
    ],
    ids=["white-mage", "scholar", "astrologian", "sage", "black-mage", "summoner", "red-mage", "pictomancer"],
)
def test_caster_and_healer_analysis_has_no_secondary_strength(job: Job, role: Role) -> None:
    """Omit unused Strength for every caster and healer, including pet jobs."""
    stats = PlayerAnalysisStats(
        job=job,
        build=_validated_build(role),
        party_bonus=1.01,
    )

    assert stats.tenacity is None
    assert stats.secondary_stat_pre_bonus is None
    assert stats.secondary_stat is None
    assert stats.secondary_stat_type is None


def test_player_analysis_stats_reject_job_from_another_role() -> None:
    """Require the selected job to belong to the validated role build."""
    with pytest.raises(ValidationError, match="is not a Healer job"):
        PlayerAnalysisStats(
            job=Job.WARRIOR,
            build=_validated_build(Role.HEALER),
            party_bonus=1.0,
        )


def test_prepared_player_analysis_accepts_encounter_member() -> None:
    """Compose a selected encounter player with valid analysis inputs."""
    encounter = _encounter()
    stats = PlayerAnalysisStats(
        job=Job.WARRIOR,
        build=_validated_build(Role.TANK),
        party_bonus=1.01,
    )

    prepared = PreparedPlayerAnalysis(
        encounter=encounter,
        player_input=PlayerAnalysisInput(player=encounter.players[0], stats=stats),
        phase_id=0,
        encounter_level=100,
    )

    assert prepared.player_input.player.player_id == 12
    assert prepared.encounter_level == 100


def test_prepared_player_analysis_rejects_player_outside_encounter() -> None:
    """Reject a selected player who is absent from the trusted encounter."""
    encounter = _encounter()
    stats = PlayerAnalysisStats(
        job=Job.WARRIOR,
        build=_validated_build(Role.TANK),
        party_bonus=1.01,
    )
    other_player = encounter.players[0].model_copy(update={"player_id": 99})

    with pytest.raises(ValidationError, match="not part of this encounter"):
        PreparedPlayerAnalysis(
            encounter=encounter,
            player_input=PlayerAnalysisInput(player=other_player, stats=stats),
            phase_id=0,
            encounter_level=100,
        )


def test_prepared_player_analysis_rejects_player_stats_role_mismatch() -> None:
    """Require prepared stats to match the encounter player's job and role."""
    encounter = _encounter()
    stats = PlayerAnalysisStats(
        job=Job.WHITE_MAGE,
        build=_validated_build(Role.HEALER),
        party_bonus=1.01,
    )

    with pytest.raises(ValidationError, match="job and role must match"):
        PlayerAnalysisInput(player=encounter.players[0], stats=stats)


def _party_fixture():
    """Create a two-player encounter with matching inputs."""
    encounter = _encounter()
    second = encounter.players[0].model_copy(update={"player_id": 13, "player_name": "Other"})
    encounter = encounter.model_copy(update={"players": [encounter.players[0], second]})
    stats = PlayerAnalysisStats(job=Job.WARRIOR, build=_validated_build(Role.TANK), party_bonus=1.01)
    players = tuple(PlayerAnalysisInput(player=player, stats=stats) for player in encounter.players)
    return encounter, players


def test_prepared_party_accepts_complete_roster_with_duplicate_jobs():
    """Match each player by identity even when jobs are repeated."""
    encounter, players = _party_fixture()
    prepared = PreparedPartyAnalysis(encounter=encounter, phase_id=0, encounter_level=100, players=players)
    assert [entry.player.player_id for entry in prepared.players] == [12, 13]


def test_party_player_analyses_inherit_shared_context():
    """Supply every player with the party encounter, phase, and level."""
    encounter, players = _party_fixture()
    encounter = encounter.model_copy(update={"encounter_id": 1079, "last_phase_index": 2})
    party = PreparedPartyAnalysis(encounter=encounter, phase_id=2, encounter_level=100, players=players)
    results = party.player_analyses()
    assert [result.player_input for result in results] == list(players)
    assert all(
        result.encounter == encounter and result.phase_id == 2 and result.encounter_level == 100 for result in results
    )


def test_party_player_analyses_rejects_encounter_without_player_support(monkeypatch):
    """Propagate player eligibility errors when a party encounter cannot be analyzed individually."""
    encounter, players = _party_fixture()
    spec = analysis_models.get_encounter_spec(encounter.encounter_id)
    assert spec is not None
    monkeypatch.setattr(analysis_models, "get_encounter_spec", lambda _id: replace(spec, player_analyzeable=False))
    party = PreparedPartyAnalysis(encounter=encounter, phase_id=0, encounter_level=100, players=players)
    with pytest.raises(ValidationError, match="not supported"):
        party.player_analyses()


@pytest.mark.parametrize(
    "case", ["missing", "duplicate", "foreign", "altered-player", "duplicate-roster", "empty"], ids=str
)
def test_prepared_party_rejects_invalid_roster_coverage(case):
    """Require each trusted roster player exactly once, with unique identities."""
    encounter, players = _party_fixture()
    if case == "missing":
        players = players[:1]
    elif case == "duplicate":
        players = (players[0], players[0])
    elif case == "foreign":
        foreign = players[1].player.model_copy(update={"player_id": 99})
        players = (players[0], PlayerAnalysisInput(player=foreign, stats=players[1].stats))
    elif case == "altered-player":
        altered = players[1].player.model_copy(update={"player_name": "Altered"})
        players = (players[0], PlayerAnalysisInput(player=altered, stats=players[1].stats))
    elif case == "duplicate-roster":
        encounter = encounter.model_copy(update={"players": [encounter.players[0], encounter.players[0]]})
    else:
        encounter = encounter.model_copy(update={"players": []})
        players = ()
    with pytest.raises(ValidationError):
        PreparedPartyAnalysis(encounter=encounter, phase_id=0, encounter_level=100, players=players)


@pytest.mark.parametrize("case", ["level", "phase", "unsupported"], ids=str)
@pytest.mark.parametrize("scope", ["player", "party"], ids=str)
def test_prepared_context_rejects_inconsistent_encounter_data(case, scope):
    """Reject incorrect level, phase, or unsupported encounters."""
    encounter, players = _party_fixture()
    level, phase = 100, 0
    if case == "level":
        level = 90
    elif case == "phase":
        phase = 1
    else:
        encounter = encounter.model_copy(update={"encounter_id": -1})
    with pytest.raises(ValidationError):
        if scope == "player":
            PreparedPlayerAnalysis(encounter=encounter, phase_id=phase, encounter_level=level, player_input=players[0])
        else:
            PreparedPartyAnalysis(encounter=encounter, phase_id=phase, encounter_level=level, players=players)


def test_prepared_context_accepts_reached_named_phase():
    """Allow a reached phase defined for the encounter."""
    encounter, players = _party_fixture()
    encounter = encounter.model_copy(update={"encounter_id": 1079, "last_phase_index": 2})
    prepared = PreparedPartyAnalysis(encounter=encounter, phase_id=2, encounter_level=100, players=players)
    assert prepared.phase_id == 2


@pytest.mark.parametrize("scope", ["player", "party"], ids=["player", "party"])
def test_prepared_context_checks_scope_specific_eligibility(monkeypatch, scope):
    """Reject a known encounter disabled for the requested analysis scope."""
    encounter, players = _party_fixture()
    spec = analysis_models.get_encounter_spec(encounter.encounter_id)
    assert spec is not None
    disabled = replace(spec, **{f"{scope}_analyzeable": False})
    monkeypatch.setattr(analysis_models, "get_encounter_spec", lambda _id: disabled)
    with pytest.raises(ValidationError, match="not supported"):
        if scope == "player":
            PreparedPlayerAnalysis(encounter=encounter, phase_id=0, encounter_level=100, player_input=players[0])
        else:
            PreparedPartyAnalysis(encounter=encounter, phase_id=0, encounter_level=100, players=players)
