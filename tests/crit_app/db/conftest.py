"""Shared fixtures for database dashboard tests."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest


@pytest.fixture
def dashboard_errors(app_database: Path) -> Path:
    """Insert player and party errors into the production schema."""
    with closing(sqlite3.connect(app_database)) as connection, connection:
        connection.execute(
            """INSERT INTO error_player_analysis (
                error_id, report_id, fight_id, player_id, encounter_id, encounter_name,
                phase_id, job, player_name, main_stat_pre_bonus, main_stat,
                main_stat_type, determination, speed, critical_hit, direct_hit,
                weapon_damage, delay, medication_amount, party_bonus, error_message,
                traceback, error_ts, error_active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "same-id",
                "report",
                7,
                1,
                93,
                "Stored encounter",
                2,
                "Warrior",
                "Player",
                4000,
                4000,
                "strength",
                1500,
                400,
                2000,
                1000,
                100,
                3.36,
                0,
                1.0,
                "failure",
                "traceback",
                "2026-11-25T10:00:00",
                1,
            ),
        )
        connection.execute(
            """INSERT INTO error_party_analysis (
                error_id, report_id, fight_id, fight_phase, encounter_id, job,
                player_name, player_id, main_stat_no_buff, secondary_stat_no_buff,
                determination, speed, critical_hit, direct_hit, weapon_damage,
                party_bonus, medication_amount, error_message, traceback, error_ts,
                error_active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "same-id",
                "report",
                7,
                1,
                9999,
                "WhiteMage",
                "Other",
                2,
                4100,
                None,
                1500,
                400,
                2000,
                1000,
                100,
                1.0,
                0,
                "party failure",
                "party traceback",
                "2026-11-24T10:00:00",
                0,
            ),
        )
    return app_database
