"""Tests for encounter persistence mappings and server-side loading."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import AnyHttpUrl, ValidationError

from crit_app_v2.db import connection
from crit_app_v2.db.encounter import (
    encounter_to_db_rows,
    get_party_analysis_calculation_info,
    get_player_analysis_job_records,
    load_encounter,
    save_encounter,
)
from crit_app_v2.db.schema import create_tables
from crit_app_v2.fflogs_encounters.models import (
    Encounter,
    EncounterPlayer,
    EncounterUrl,
    LimitBreakActor,
)
from crit_app_v2.game_data import Job, Role


def _encounter(players: list[EncounterPlayer]) -> Encounter:
    """Build a small validated encounter for persistence tests."""
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://de.fflogs.com/reports/abcdefghijklmnop?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=123.4,
        excluded_enemy_ids=[101, 102],
        players=players,
        limit_break=None,
    )


def _player(player_id: int, job: Job, role: Role) -> EncounterPlayer:
    """Build one player record for an encounter fixture."""
    return EncounterPlayer(
        player_name=f"Player {player_id}",
        player_server="Test Server",
        player_id=player_id,
        pet_ids=[player_id + 1000],
        job=job,
        role=role,
    )


def _prepare_database(path: Path) -> None:
    """Create the application schema in a temporary SQLite database."""
    with closing(sqlite3.connect(path)) as db_connection:
        create_tables(db_connection)
        db_connection.commit()


def test_encounter_mapper_creates_a_row_for_each_player() -> None:
    """Map encounter metadata and each player into schema-ordered rows."""
    encounter = _encounter(
        [
            _player(10, Job.WARRIOR, Role.TANK),
            _player(11, Job.WHITE_MAGE, Role.HEALER),
        ]
    )

    rows = encounter_to_db_rows(encounter)

    assert len(rows) == 2
    assert rows[0] == (
        "abcdefghijklmnop",
        7,
        93,
        0,
        "Black Cat",
        123.4,
        "Player 10",
        "Test Server",
        10,
        "[1010]",
        "[101, 102]",
        "Warrior",
        "Tank",
    )


def test_saved_encounter_loads_as_a_validated_model(monkeypatch, tmp_path: Path) -> None:
    """Save an encounter and reconstruct its typed model from server storage."""
    database_path = tmp_path / "encounters.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    _prepare_database(database_path)
    original = _encounter(
        [
            _player(10, Job.WARRIOR, Role.TANK),
            _player(11, Job.WHITE_MAGE, Role.HEALER),
        ]
    )

    save_encounter(original)
    loaded = load_encounter("abcdefghijklmnop", 7)

    assert loaded is not None
    assert loaded.encounter_url.report_id == "abcdefghijklmnop"
    assert loaded.encounter_url.fight_id == 7
    assert loaded.encounter_name == original.encounter_name
    assert loaded.players == original.players
    assert loaded.excluded_enemy_ids == original.excluded_enemy_ids
    assert loaded.limit_break is None


def test_saving_encounter_replaces_a_stale_roster(monkeypatch, tmp_path: Path) -> None:
    """Replace old fight rows so players removed from a roster do not remain."""
    database_path = tmp_path / "encounters.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    _prepare_database(database_path)

    save_encounter(
        _encounter(
            [
                _player(10, Job.WARRIOR, Role.TANK),
                _player(11, Job.WHITE_MAGE, Role.HEALER),
            ]
        )
    )
    save_encounter(_encounter([_player(10, Job.WARRIOR, Role.TANK)]))

    loaded = load_encounter("abcdefghijklmnop", 7)

    assert loaded is not None
    assert [player.player_id for player in loaded.players] == [10]


def test_limit_break_round_trips_and_is_removed_with_stale_roster(app_database) -> None:
    """Store the non-playable actor separately and remove it when absent on refresh."""
    original = _encounter([_player(10, Job.WARRIOR, Role.TANK)])
    original = original.model_copy(update={"limit_break": LimitBreakActor(player_id=99)})

    save_encounter(original)
    loaded = load_encounter("abcdefghijklmnop", 7)

    assert loaded is not None
    assert loaded.players == original.players
    assert loaded.limit_break == original.limit_break
    assert encounter_to_db_rows(original)[-1][6:] == (
        "Limit Break",
        None,
        99,
        None,
        "[101, 102]",
        "LimitBreak",
        "Limit Break",
    )
    assert get_party_analysis_calculation_info("abcdefghijklmnop", 7) == (93, 99, {10: [1010], 99: None})
    assert [row["player_id"] for row in get_player_analysis_job_records("abcdefghijklmnop", 7)] == [10]

    original = original.model_copy(update={"limit_break": None})
    save_encounter(original)
    loaded = load_encounter("abcdefghijklmnop", 7)
    assert loaded is not None
    assert loaded.limit_break is None


def test_loads_legacy_limit_break_row(app_database) -> None:
    """Reconstruct legacy limit break rows without treating them as playable jobs."""
    save_encounter(_encounter([_player(1, Job.WARRIOR, Role.TANK)]))
    with connection.get_connection() as db:
        db.execute(
            "INSERT INTO encounter SELECT report_id, fight_id, encounter_id, last_phase_index, encounter_name, "
            "kill_time, 'Limit Break', NULL, 99, NULL, excluded_enemy_ids, 'LimitBreak', 'Limit Break' "
            "FROM encounter WHERE player_id = 1"
        )
    loaded = load_encounter("abcdefghijklmnop", 7)
    assert loaded is not None
    assert loaded.limit_break == LimitBreakActor(player_id=99)
    assert len(loaded.players) == 1


@pytest.mark.parametrize("second_job", ["LimitBreak", "Warrior"], ids=["duplicate-actor", "mismatched-job"])
def test_load_rejects_invalid_limit_break_rows(app_database, second_job) -> None:
    """Reject duplicate actors and rows with inconsistent limit break identifiers."""
    save_encounter(_encounter([_player(1, Job.WARRIOR, Role.TANK)]))
    with connection.get_connection() as db:
        db.execute(
            "INSERT INTO encounter SELECT report_id, fight_id, encounter_id, last_phase_index, encounter_name, "
            "kill_time, 'Limit Break', NULL, 99, NULL, excluded_enemy_ids, ?, 'Limit Break' "
            "FROM encounter WHERE player_id = 1",
            (second_job,),
        )
        if second_job == "LimitBreak":
            db.execute(
                "INSERT INTO encounter SELECT report_id, fight_id, encounter_id, last_phase_index, encounter_name, "
                "kill_time, player_name, player_server, 100, pet_ids, excluded_enemy_ids, job, role "
                "FROM encounter WHERE player_id = 99"
            )
    with pytest.raises((ValueError, ValidationError)):
        load_encounter("abcdefghijklmnop", 7)


def test_load_rejects_limit_break_with_pets(app_database) -> None:
    """Reject stored pet IDs for the non-playable limit break actor."""
    encounter = _encounter([_player(1, Job.WARRIOR, Role.TANK)])
    encounter = encounter.model_copy(update={"limit_break": LimitBreakActor(player_id=99)})
    save_encounter(encounter)
    with connection.get_connection() as db:
        db.execute("UPDATE encounter SET pet_ids = '[101]' WHERE player_id = 99")

    with pytest.raises(ValueError, match="cannot have pets"):
        load_encounter("abcdefghijklmnop", 7)


def test_load_encounter_returns_none_when_no_player_rows_exist(monkeypatch, tmp_path: Path) -> None:
    """Return None rather than fabricating encounter data for a missing key."""
    database_path = tmp_path / "encounters.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    _prepare_database(database_path)

    assert load_encounter("abcdefghijklmnop", 7) is None
