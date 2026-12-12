"""Tests for validated FFLogs encounter response models."""

import pytest
from pydantic import AnyHttpUrl, ValidationError

from crit_app_v2.fflogs_encounters.models import (
    Encounter,
    EncounterUrl,
    FFLogsEncounterFight,
    FFLogsPlayerDetails,
)
from crit_app_v2.game_data import Role

_BASE_FIGHT = {"name": "Test encounter", "encounterID": 123, "startTime": 1000, "endTime": 2500}


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "kill": None,
            "startTime": 1000.5,
            "endTime": 2500.75,
            "combatTime": None,
            "lastPhase": None,
            "friendlyPets": None,
            "enemyNPCs": None,
        },
        {
            "kill": True,
            "combatTime": 1499.5,
            "lastPhase": 2,
            "friendlyPets": [None, {"id": None, "petOwner": None}],
            "enemyNPCs": [None, {"gameID": None, "id": None}],
        },
    ],
    ids=["null-fields-and-float-times", "null-list-entries-and-ids"],
)
def test_encounter_fight_parses_nullable_fflogs_payloads(overrides):
    """Parse the nulls and fractional timestamps that FFLogs actually returns."""
    fight = FFLogsEncounterFight.model_validate({**_BASE_FIGHT, **overrides})

    assert fight.start_time == overrides.get("startTime", 1000)
    assert fight.combat_time == overrides.get("combatTime")


def test_player_details_allows_a_role_group_to_be_missing():
    """Treat an omitted role group as empty report data rather than invalid."""
    player_details = FFLogsPlayerDetails.model_validate(
        {
            "tanks": [
                {
                    "name": "Tank Player",
                    "id": 4,
                    "server": "Hyperion",
                    "type": "Paladin",
                }
            ],
            "dps": [
                {
                    "name": "DPS Player",
                    "id": 5,
                    "server": "Cactuar",
                    "type": "Pictomancer",
                }
            ],
        }
    )

    assert player_details.tanks is not None
    assert player_details.tanks[0].job == "Paladin"
    assert player_details.dps is not None
    assert player_details.dps[0].job == "Pictomancer"
    assert player_details.healers is None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=last&type=damage-done",
        "https://de.fflogs.com/reports/GpW6qnBmTML1zZC4#fight=3",
    ],
    ids=["query", "fragment"],
)
def test_with_fight_id_builds_canonical_url(url):
    """Rebuild the URL on the same host with an explicit fight ID."""
    result = EncounterUrl(build_url=AnyHttpUrl(url)).with_fight_id(12)

    assert result.fight_id == 12
    assert result.report_id == "GpW6qnBmTML1zZC4"
    assert str(result.build_url).endswith("/reports/GpW6qnBmTML1zZC4?fight=12")


@pytest.mark.parametrize("fight", ["37", "last"], ids=["numeric-fight", "last-fight"])
def test_encounter_url_round_trips_through_serialization(fight):
    """Preserve the URL and derived identifiers through Python and JSON dumps."""
    original = EncounterUrl(build_url=AnyHttpUrl(f"https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight={fight}"))
    for restored in (
        EncounterUrl.model_validate(original.model_dump()),
        EncounterUrl.model_validate_json(original.model_dump_json()),
    ):
        assert restored == original
        assert restored.report_id == "GpW6qnBmTML1zZC4"
        assert restored.fight_id == (37 if fight == "37" else "last")


def test_encounter_round_trips_nested_url():
    """Serialize an encounter without making its nested URL invalid on reload."""
    encounter = Encounter.model_validate(
        {
            "encounter_url": {"build_url": "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=37"},
            "fight_id_resolved": 37,
            "encounter_id": 98,
            "encounter_name": "Boss",
            "last_phase_index": 0,
            "kill_time": 65.5,
            "excluded_enemy_ids": [],
            "players": [],
            "limit_break": None,
        }
    )
    assert Encounter.model_validate(encounter.model_dump(mode="json")) == encounter


def test_players_by_role_orders_roles_and_ids():
    """Group players under every role in enum order, sorted by FFLogs ID."""

    def player(pid, job, role):
        return {
            "player_name": f"P{pid}",
            "player_server": "S",
            "player_id": pid,
            "pet_ids": [],
            "job": job,
            "role": role,
        }

    encounter = Encounter.model_validate(
        {
            "encounter_url": {"build_url": "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=37"},
            "fight_id_resolved": 37,
            "encounter_id": 98,
            "encounter_name": "Boss",
            "last_phase_index": 2,
            "kill_time": 65.5,
            "excluded_enemy_ids": [],
            "players": [player(9, "Paladin", "Tank"), player(2, "Warrior", "Tank"), player(5, "WhiteMage", "Healer")],
            "limit_break": None,
        }
    )

    grouped = encounter.players_by_role()

    assert list(grouped) == list(Role)
    assert [p.player_id for p in grouped[Role.TANK]] == [2, 9]
    assert grouped[Role.MELEE] == []


@pytest.mark.parametrize("count", [8, 9], ids=["eight-accepted", "nine-rejected"])
def test_encounter_limits_playable_characters(count):
    """Accept at most eight playable actors, excluding the Limit Break actor."""
    data = {
        "encounter_url": {"build_url": "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=37"},
        "fight_id_resolved": 37,
        "encounter_id": 98,
        "encounter_name": "Boss",
        "last_phase_index": 0,
        "kill_time": 65.5,
        "excluded_enemy_ids": [],
        "players": [
            {
                "player_name": f"P{i}",
                "player_server": "S",
                "player_id": i,
                "pet_ids": [],
                "job": "Paladin",
                "role": "Tank",
            }
            for i in range(count)
        ],
        "limit_break": {"player_id": 99},
    }
    if count == 9:
        with pytest.raises(ValidationError, match="at most 8 playable"):
            Encounter.model_validate(data)
    else:
        assert len(Encounter.model_validate(data).players) == 8
