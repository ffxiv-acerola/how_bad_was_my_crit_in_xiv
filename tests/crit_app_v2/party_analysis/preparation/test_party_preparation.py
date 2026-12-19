"""Tests for trusted preparation of all party player inputs."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer, EncounterUrl
from crit_app_v2.game_data import STAT_INPUTS, Job, Role, Stats, required_stats
from crit_app_v2.game_data.encounters import ENCOUNTER_SPECS
from crit_app_v2.party_analysis.calculation.calculation_settings import party_calculation_settings
from crit_app_v2.party_analysis.persistence import prior_analyses
from crit_app_v2.party_analysis.preparation.party import (
    PartyPreparationError,
    PartyPreparationErrorCode,
    prepare_party_analysis,
)


@pytest.fixture
def party_data():
    """Build a mixed-role encounter and a shuffled collection of stat fields."""
    players = tuple(
        EncounterPlayer(player_name=name, player_server="S", player_id=pid, pet_ids=(), job=job, role=role)
        for name, pid, job, role in [("Healer", 2, Job.WHITE_MAGE, Role.HEALER), ("Tank", 1, Job.WARRIOR, Role.TANK)]
    )
    encounter = Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=(),
        players=players,
        limit_break=None,
    )
    entries = [
        ({"type": "party-stat", "player_id": player.player_id, "stat": stat.value}, STAT_INPUTS[stat].lower)
        for player in players
        for stat in Stats
        if stat in required_stats(player.role)
    ]
    return encounter, list(reversed(entries))


def test_prepare_all_players_uses_trusted_roles_and_derived_bonus(party_data):
    """Pair shuffled form values with their trusted players and shared context."""
    encounter, entries = party_data
    prepared = prepare_party_analysis(encounter, "0", [entry[0] for entry in entries], [entry[1] for entry in entries])
    assert [entry.player.player_id for entry in prepared.players] == [2, 1]
    assert [entry.stats.party_bonus for entry in prepared.players] == [1.02, 1.02]
    assert prepared.players[1].stats.tenacity == STAT_INPUTS[Stats.TENACITY].lower
    assert len(prepared.player_analyses()) == 2


@pytest.mark.parametrize(
    ("stat_ids", "values"),
    [(None, []), ((), []), ([], None), ([], ()), ([None], [4000]), (["invalid"], [4000])],
    ids=["missing-ids", "tuple-ids", "missing-values", "tuple-values", "null-id", "text-id"],
)
def test_invalid_raw_stat_payload_shape_is_rejected(party_data, stat_ids, values):
    """Classify malformed raw stat lists before preparing any player."""
    encounter, _ = party_data
    with pytest.raises(PartyPreparationError) as error:
        prepare_party_analysis(encounter, "0", stat_ids, values)
    assert error.value.code is PartyPreparationErrorCode.PAYLOAD


@pytest.mark.parametrize(
    "case",
    [
        "missing-player",
        "missing-stat",
        "duplicate-stat",
        "foreign-player",
        "unknown-stat",
        "invalid-stat",
        "extra-tenacity",
        "length",
        "bad-phase",
    ],
    ids=[
        "missing-player",
        "missing-stat",
        "duplicate-stat",
        "foreign-player",
        "unknown-stat",
        "invalid-stat",
        "extra-tenacity",
        "length",
        "bad-phase",
    ],
)
def test_invalid_party_submission_is_rejected(party_data, case):
    """Reject malformed fields, roster mismatches, invalid builds, and phases."""
    encounter, entries = party_data
    if case == "missing-player":
        entries = [entry for entry in entries if entry[0]["player_id"] != 2]
    elif case == "missing-stat":
        entries.pop()
    elif case == "duplicate-stat":
        entries.append(entries[0])
    elif case == "foreign-player":
        entries.append(({"type": "party-stat", "player_id": 99, "stat": "main_stat"}, 4000))
    elif case == "unknown-stat":
        entries.append(({"type": "party-stat", "player_id": 1, "stat": "unknown"}, 4000))
    elif case == "invalid-stat":
        entry = next(
            i for i, item in enumerate(entries) if item[0]["player_id"] == 2 and item[0]["stat"] == Stats.MAIN_STAT
        )
        entries[entry] = (entries[entry][0], STAT_INPUTS[Stats.MAIN_STAT].lower - 1)
    elif case == "extra-tenacity":
        entries.append(({"type": "party-stat", "player_id": 2, "stat": "tenacity"}, 400))
    ids, values = [entry[0] for entry in entries], [entry[1] for entry in entries]
    if case == "length":
        values.pop()
    with pytest.raises(PartyPreparationError):
        prepare_party_analysis(encounter, "not-a-phase" if case == "bad-phase" else "0", ids, values)


def test_party_preparation_uses_party_eligibility(party_data, monkeypatch):
    """Prepare player builds when the encounter supports party analysis only."""
    from crit_app_v2.game_data.encounters import ENCOUNTER_SPECS

    encounter, entries = party_data
    spec = ENCOUNTER_SPECS[encounter.encounter_id]
    monkeypatch.setitem(ENCOUNTER_SPECS, spec.encounter_id, replace(spec, player_analyzeable=False))
    prepared = prepare_party_analysis(
        encounter, 0, [identifier for identifier, _ in entries], [value for _, value in entries]
    )
    assert {entry.player.player_id for entry in prepared.players} == {1, 2}


@pytest.mark.parametrize("missing", [False, True], ids=["all-players-found", "player-missing"])
def test_lookup_returns_matches_by_player_id(party_data, monkeypatch, missing):
    """Look up each prepared player and search for a party only with all IDs."""
    encounter, entries = party_data
    party = prepare_party_analysis(encounter, "0", [entry[0] for entry in entries], [entry[1] for entry in entries])
    searches = []

    def search(*args):
        searches.append(args)
        return (None, False) if missing and args[4] == 1 else (f"analysis-{args[4]}", args[4] == 2)

    monkeypatch.setattr(prior_analyses, "search_prior_player_analyses", search)
    party_searches = []
    monkeypatch.setattr(
        prior_analyses,
        "check_prior_party_analysis_via_player_analyses",
        lambda ids: party_searches.append(ids) or ("party", 1),
    )
    result = prior_analyses.find_prior_party_analyses(party)
    assert set(result.players) == {1, 2}
    assert result.players[2].analysis_id == "analysis-2"
    assert result.players[2].needs_recompute is True
    assert result.players[1].analysis_id == (None if missing else "analysis-1")
    assert result.players[1].needs_recompute is False
    assert all(args[-1] == 1.02 for args in searches)
    assert party_searches == ([] if missing else [["analysis-2", "analysis-1"]])
    assert result.party_analysis_id == (None if missing else "party")
    assert result.needs_recompute is (not missing)


def test_prior_lookup_reuses_provider_backed_player_results(app_database, party_data):
    """Find a four-player party using existing reports with provider metadata."""
    from crit_app_v2.db.party_analysis import update_party_report_table
    from crit_app_v2.db.player_analysis import PlayerAnalysisRecord, PlayerBuildReference, update_report_table

    encounter, entries = party_data
    extra = tuple(
        EncounterPlayer(
            player_name=f"Melee {pid}", player_server="S", player_id=pid, pet_ids=(), job=Job.NINJA, role=Role.MELEE
        )
        for pid in (3, 4)
    )
    encounter = encounter.model_copy(update={"players": (*encounter.players, *extra)})
    entries += [
        ({"type": "party-stat", "player_id": player.player_id, "stat": stat.value}, STAT_INPUTS[stat].lower)
        for player in extra
        for stat in Stats
        if stat in required_stats(player.role)
    ]
    party = prepare_party_analysis(encounter, 0, [entry[0] for entry in entries], [entry[1] for entry in entries])
    ids = []
    for player in party.player_analyses():
        analysis_id = f"player-{player.player_input.player.player_id}"
        ids.append(analysis_id)
        record = PlayerAnalysisRecord.from_prepared(
            player,
            analysis_id,
            "Black Cat",
            100,
            PlayerBuildReference("etro.gg", "https://etro.gg/gearset/example", "build-id", None),
        )
        update_report_table(record)
    update_party_report_table(("party", "abcdefghijklmnop", 7, 0, *ids, None, None, None, None, 0))
    result = prior_analyses.find_prior_party_analyses(party)
    assert {player_id: match.analysis_id for player_id, match in result.players.items()} == {
        player.player_id: f"player-{player.player_id}" for player in encounter.players
    }
    assert result.party_analysis_id == "party"
    assert result.needs_recompute is False


@pytest.mark.parametrize(
    ("encounter_id", "phase", "kill", "expected"),
    [(93, "0", True, True), (1079, "0", True, True), (1079, "0", False, False), (1079, "2", True, False)],
    ids=["whole-fight-kill", "fru-whole-fight-kill", "fru-wipe", "fru-phase"],
)
def test_prepared_party_identifies_kill_time_analysis(party_data, encounter_id, phase, kill, expected):
    """Determine kill-time eligibility from the prepared phase and rotation outcome."""
    encounter, entries = party_data
    encounter = encounter.model_copy(
        update={"encounter_id": encounter_id, "last_phase_index": 5 if encounter_id == 1079 else 0}
    )
    prepared = prepare_party_analysis(
        encounter, phase, [entry[0] for entry in entries], [entry[1] for entry in entries]
    )
    rotations = [SimpleNamespace(kill=kill, fight_end_time=100_000) for player in prepared.players]
    assert prepared.perform_kill_time_analysis(rotations) is expected


def test_party_settings_cover_supported_encounter_levels():
    """Every analyzable party encounter must have total-damage sampling settings."""
    for level in {spec.level for spec in ENCOUNTER_SPECS.values() if spec.party_analyzeable}:
        settings = party_calculation_settings(level)
        assert settings["analysis_time"] == 1
        assert settings["rotation_delta"] > 0 and settings["rotation_step"] > 0 and settings["action_delta"] > 0
