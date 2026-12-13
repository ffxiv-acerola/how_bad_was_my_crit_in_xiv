"""Tests for normalizing FFLogs encounter-info responses and validating encounter URLs."""

import pytest
from pydantic import AnyHttpUrl, ValidationError

from crit_app_v2.fflogs_encounters import encounters
from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.fflogs_encounters.models import EncounterUrl
from crit_app_v2.game_data import Role

URL = EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=7"))


def _player(name: str, pid: int, job: str) -> dict:
    """Build one FFLogs player-details entry."""
    return {"name": name, "id": pid, "server": "S", "type": job}


def _report(
    *,
    fight_overrides: dict | None = None,
    details: dict | None = None,
    fights: list | None = None,
    entries: list | None = None,
) -> dict:
    """Build an EncounterInfo payload, overriding fight fields or player details."""
    fight = {
        "name": "Boss",
        "encounterID": 98,
        "kill": True,
        "startTime": 1000,
        "endTime": 61000,
        "combatTime": None,
        "lastPhase": 0,
        "friendlyPets": None,
        "enemyNPCs": None,
        **(fight_overrides or {}),
    }
    return {
        "fights": [fight] if fights is None else fights,
        "playerDetails": {"data": {"playerDetails": details or {"tanks": [_player("A", 3, "Paladin")]}}},
        "table": {"data": {"entries": entries if entries is not None else []}},
    }


@pytest.fixture
def respond(monkeypatch):
    """Return a function that makes the FFLogs client answer with a payload."""

    def _respond(payload):
        monkeypatch.setattr(encounters, "query_report", lambda *_a, **_k: payload)

    return _respond


def test_limit_break_is_separate_from_playable_players(respond):
    """Normalize the damage-table limit break actor without adding it to the roster."""
    respond(_report(entries=[{"name": "A", "id": 3}, {"name": "Limit Break", "id": 99, "icon": "LimitBreak"}]))

    encounter = encounters._query_encounter_info(URL, 7)

    assert [player.player_id for player in encounter.players] == [3]
    assert encounter.limit_break is not None
    assert encounter.limit_break.player_id == 99


def test_no_limit_break_damage_produces_no_actor(respond):
    """Allow fights without a damage-table limit break actor."""
    respond(_report(entries=[{"name": "A", "id": 3}]))

    assert encounters._query_encounter_info(URL, 7).limit_break is None


def test_oversized_roster_is_a_typed_fflogs_error(respond):
    """Reject an oversized roster through the FFLogs error boundary."""
    respond(_report(details={"tanks": [_player(f"P{i}", i, "Paladin") for i in range(9)]}))
    with pytest.raises(FFLogsError) as error:
        encounters._query_encounter_info(URL, 7)
    assert error.value.category is FFLogsErrorCategory.TOO_MANY_PLAYERS


@pytest.mark.parametrize(
    "entries",
    [[{"name": "Limit Break"}], [{"name": "Limit Break", "id": 99}, {"name": "Limit Break", "id": 100}]],
    ids=["missing-id", "duplicate-actors"],
)
def test_invalid_limit_break_entries_are_typed_errors(respond, entries):
    """Reject malformed or ambiguous limit break actor data."""
    respond(_report(entries=entries))

    with pytest.raises(FFLogsError) as error:
        encounters._query_encounter_info(URL, 7)

    assert error.value.category is FFLogsErrorCategory.UNEXPECTED_RESPONSE


def test_missing_damage_table_is_an_unexpected_response(respond):
    """Do not confuse a missing damage table with a fight without limit breaks."""
    report = _report()
    del report["table"]
    respond(report)

    with pytest.raises(FFLogsError) as error:
        encounters._query_encounter_info(URL, 7)

    assert error.value.category is FFLogsErrorCategory.UNEXPECTED_RESPONSE


def test_combat_time_is_preferred_over_wall_clock_duration(respond):
    """Use combat time, in seconds, when FFLogs provides it."""
    respond(_report(fight_overrides={"combatTime": 45000}))

    assert encounters._query_encounter_info(URL, 7).kill_time == 45


def test_wall_clock_duration_is_the_fallback_kill_time(respond):
    """Fall back to end minus start when combat time is missing."""
    respond(_report())

    assert encounters._query_encounter_info(URL, 7).kill_time == 60


def test_players_are_ordered_by_role_group_and_given_their_job_role(respond):
    """List healers, then tanks, then DPS, each with the role derived from its job."""
    respond(
        _report(
            details={
                "dps": [_player("D", 5, "Pictomancer")],
                "tanks": [_player("T", 3, "Paladin")],
                "healers": [_player("H", 4, "WhiteMage")],
            }
        )
    )

    encounter = encounters._query_encounter_info(URL, 7)
    players = encounter.players

    assert [(p.player_id, p.role) for p in players] == [
        (4, Role.HEALER),
        (3, Role.TANK),
        (5, Role.MAGICAL_RANGED),
    ]
    assert all(player.pet_ids is None for player in players)
    assert encounter.excluded_enemy_ids is None


def test_pets_are_assigned_to_their_owners_and_null_entries_ignored(respond):
    """Attach each pet ID to its owner, skipping null pets and pets without an ID."""
    respond(
        _report(
            fight_overrides={
                "friendlyPets": [
                    None,
                    {"id": 100, "petOwner": 3},
                    {"id": 101, "petOwner": 4},
                    {"id": None, "petOwner": 3},
                ]
            },
            details={"tanks": [_player("T", 3, "Paladin")], "healers": [_player("H", 4, "WhiteMage")]},
        )
    )

    players = {p.player_id: p for p in encounters._query_encounter_info(URL, 7).players}

    assert players[3].pet_ids == (100,)
    assert players[4].pet_ids == (101,)


def test_excluded_enemy_actor_ids_are_resolved_from_game_ids(respond):
    """Report actor IDs of enemies that the encounter excludes, ignoring null entries."""
    respond(
        _report(
            fight_overrides={
                "encounterID": 1079,
                "enemyNPCs": [None, {"gameID": 17828, "id": 55}, {"gameID": 1, "id": 56}, {"gameID": None, "id": 57}],
            }
        )
    )

    assert encounters._query_encounter_info(URL, 7).excluded_enemy_ids == (55,)


def test_unknown_job_is_an_unexpected_response(respond):
    """Reject a job FFLogs reports that the application does not know."""
    respond(_report(details={"tanks": [_player("T", 3, "Gunbreaker2")]}))

    with pytest.raises(FFLogsError) as error:
        encounters._query_encounter_info(URL, 7)

    assert error.value.category is FFLogsErrorCategory.UNEXPECTED_RESPONSE


@pytest.mark.parametrize(
    ("payload", "category"),
    [
        (_report(fights=[]), FFLogsErrorCategory.NO_FIGHTS),
        ({"fights": "nonsense"}, FFLogsErrorCategory.UNEXPECTED_RESPONSE),
    ],
    ids=["no-fights", "malformed-report"],
)
def test_missing_or_malformed_fights_are_typed_errors(respond, payload, category):
    """Normalize an empty or malformed fight list to a typed error."""
    respond(payload)

    with pytest.raises(FFLogsError) as error:
        encounters._query_encounter_info(URL, 7)

    assert error.value.category is category


@pytest.mark.parametrize("fight", ["7", "last"], ids=["numeric", "last"])
def test_valid_fight_values_are_accepted(fight):
    """Accept numeric and ``last`` fights."""
    url = EncounterUrl(build_url=AnyHttpUrl(f"https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight={fight}"))

    assert url.fight_id == (7 if fight == "7" else "last")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/reports/GpW6qnBmTML1zZC4?fight=7",
        "https://es.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=7",
        "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4",
        "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=abc",
        "https://www.fflogs.com/reports/short?fight=7",
        "https://www.fflogs.com/reports/GpW6qnBmTML1zZC4/extra?fight=7",
        "https://www.fflogs.com/guild/GpW6qnBmTML1zZC4?fight=7",
        "https://www.fflogs.com/reports?fight=7",
    ],
    ids=[
        "other-host",
        "unsupported-subdomain",
        "missing-fight",
        "non-numeric-fight",
        "short-report-id",
        "extra-path",
        "not-reports-path",
        "no-report-id",
    ],
)
def test_invalid_encounter_urls_are_rejected(url):
    """Reject URLs that are not a FFLogs report with a fight."""
    with pytest.raises(ValidationError):
        EncounterUrl(build_url=AnyHttpUrl(url))


def test_fetch_encounter_with_numeric_fight_skips_the_last_fight_lookup(monkeypatch):
    """Use the fight ID in the URL without asking FFLogs for the last fight."""
    operations = []

    def fake_query(_query, variables, operation_name):
        operations.append(operation_name)
        return _report()

    monkeypatch.setattr(encounters, "query_report", fake_query)

    result = encounters.fetch_encounter("  https://www.fflogs.com/reports/GpW6qnBmTML1zZC4?fight=7  ")

    assert operations == ["EncounterInfo"]
    assert result.fight_id_resolved == 7


def test_fetch_encounter_rejects_text_that_is_not_a_url():
    """Report non-URL text as an invalid URL."""
    with pytest.raises(FFLogsError) as error:
        encounters.fetch_encounter("not a url")

    assert error.value.category is FFLogsErrorCategory.INVALID_URL
