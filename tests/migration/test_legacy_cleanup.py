"""Tests for the transactional legacy-analysis cleanup."""

import sqlite3
from pathlib import Path

import pytest

from crit_app_v2.db import connection
from crit_app_v2.db.player_analysis import PlayerAnalysisRecord, update_report_table
from crit_app_v2.db.schema import create_tables
from crit_app_v2.game_data import JOB_SPECS, STAT_INPUTS, Job, Role, Stats
from migration.clean_legacy_analyses import MigrationVerificationError, migrate


@pytest.fixture
def app_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Create the production schema in an isolated temporary database."""
    database_path = tmp_path / "test.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    with sqlite3.connect(database_path) as db:
        create_tables(db)
    return database_path


def _report(analysis_id: str, **overrides: object) -> PlayerAnalysisRecord:
    """Build a stored player analysis at valid lower stat boundaries."""
    data: dict[str, object] = {
        "analysis_id": analysis_id,
        "report_id": "abcdefghijklmnop",
        "fight_id": 7,
        "phase_id": 0,
        "encounter_name": "Boss",
        "active_dps_time": 100.0,
        "job": Job.WARRIOR,
        "player_name": "Player",
        "main_stat_pre_bonus": STAT_INPUTS[Stats.MAIN_STAT].lower,
        "main_stat": 3150,
        "main_stat_type": "strength",
        "secondary_stat_pre_bonus": STAT_INPUTS[Stats.TENACITY].lower,
        "secondary_stat": STAT_INPUTS[Stats.TENACITY].lower,
        "secondary_stat_type": "tenacity",
        "determination": STAT_INPUTS[Stats.DETERMINATION].lower,
        "speed": STAT_INPUTS[Stats.SPEED_STAT].lower,
        "critical_hit": STAT_INPUTS[Stats.CRITICAL_HIT].lower,
        "direct_hit": STAT_INPUTS[Stats.DIRECT_HIT].lower,
        "weapon_damage": STAT_INPUTS[Stats.WEAPON_DAMAGE].lower,
        "delay": 3.36,
        "medication_amount": -1,
        "party_bonus": 1.05,
    }
    data.update(overrides)
    return PlayerAnalysisRecord.model_validate(data)


def _run_cleanup(path: Path) -> None:
    """Execute the migration against a temporary production-schema DB."""
    with sqlite3.connect(path) as db:
        migrate(db)


@pytest.mark.parametrize("stat", list(Stats), ids=[stat.value for stat in Stats])
@pytest.mark.parametrize("boundary", ["lower", "upper"], ids=["minimum", "maximum"])
def test_cleanup_respects_every_canonical_stat_boundary(app_database, stat, boundary):
    """Delete out-of-range reports while keeping reports on inclusive boundaries."""
    column = {
        Stats.MAIN_STAT: "main_stat_pre_bonus",
        Stats.DETERMINATION: "determination",
        Stats.SPEED_STAT: "speed",
        Stats.CRITICAL_HIT: "critical_hit",
        Stats.DIRECT_HIT: "direct_hit",
        Stats.WEAPON_DAMAGE: "weapon_damage",
        Stats.TENACITY: "secondary_stat_pre_bonus",
    }[stat]
    limits = STAT_INPUTS[stat]
    value = getattr(limits, boundary)
    outside = value - 1 if boundary == "lower" else value + 1
    update_report_table(_report("valid", **{column: value}))
    update_report_table(_report("invalid", **{column: outside}))

    _run_cleanup(app_database)

    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("valid",)]


@pytest.mark.parametrize(
    "job",
    [job for job, spec in JOB_SPECS.items() if spec.role is Role.TANK],
    ids=lambda job: job.value,
)
def test_cleanup_requires_tenacity_for_every_tank(app_database, job):
    """Remove Tank reports with missing Tenacity."""
    update_report_table(_report("invalid", job=job, secondary_stat_pre_bonus=None))

    _run_cleanup(app_database)

    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT count(*) FROM report").fetchone()[0] == 0


def test_cleanup_preserves_non_tank_legacy_secondary_stats(app_database):
    """Do not treat legacy healer Strength as Tank Tenacity."""
    update_report_table(_report("healer", job=Job.WHITE_MAGE, secondary_stat_pre_bonus=214))

    _run_cleanup(app_database)

    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("healer",)]


def test_cleanup_removes_player_history_and_dependent_party_reports(app_database):
    """Delete invalid player records and party analyses that reference them."""
    update_report_table(_report("invalid", determination=0))
    update_report_table(_report("valid"))
    with sqlite3.connect(app_database) as db:
        db.executemany(
            "INSERT INTO access VALUES (?, ?)",
            [(name, "2024-01-01") for name in ("invalid", "valid", "party-invalid", "party-valid")],
        )
        db.executemany(
            "INSERT INTO creation_player_analysis VALUES (?, ?)",
            [(name, "2024-01-01") for name in ("invalid", "valid")],
        )
        for party, player in (("party-invalid", "invalid"), ("party-valid", "valid")):
            db.execute(
                "INSERT INTO party_report VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, ?)",
                (party, "abcdefghijklmnop", 7, 0, player, "p2", "p3", "p4", 0),
            )

    _run_cleanup(app_database)

    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("valid",)]
        assert set(db.execute("SELECT party_analysis_id FROM party_report").fetchall()) == {
            ("party-valid",),
        }
        assert db.execute("SELECT analysis_id FROM creation_player_analysis").fetchall() == [("valid",)]
        assert set(db.execute("SELECT analysis_id FROM access").fetchall()) == {
            ("valid",),
            ("party-valid",),
        }


def test_cleanup_repairs_unambiguous_limit_break_times(app_database):
    """Use unanimous playable-player kill times and allow repeated runs."""
    with sqlite3.connect(app_database) as db:
        rows = [
            (7, 1, "Warrior", "Tank", 100.0),
            (7, 2, "WhiteMage", "Healer", 100.0),
            (7, 3, "LimitBreak", "Limit Break", 105.0),
        ]
        db.executemany(
            "INSERT INTO encounter VALUES ('abcdefghijklmnop', ?, 93, 0, 'Boss', ?, 'Actor', NULL, ?, NULL, NULL, ?, ?)",
            [(fight, time, actor, job, role) for fight, actor, job, role, time in rows],
        )

    _run_cleanup(app_database)
    _run_cleanup(app_database)

    with sqlite3.connect(app_database) as db:
        assert db.execute(
            "SELECT fight_id, kill_time FROM encounter WHERE job='LimitBreak' ORDER BY fight_id"
        ).fetchall() == [
            (7, 100.0),
        ]


@pytest.mark.parametrize("times", [(100.0, 101.0), ()], ids=["disagreement", "no-players"])
def test_cleanup_aborts_on_ambiguous_limit_break_times(app_database, times):
    """Roll back prior deletions when playable-player kill times are ambiguous."""
    update_report_table(_report("invalid", determination=0))
    with sqlite3.connect(app_database) as db:
        rows = [(time, index + 1, "Warrior", "Tank") for index, time in enumerate(times)]
        rows.append((105.0, 10, "LimitBreak", "Limit Break"))
        db.executemany(
            "INSERT INTO encounter VALUES ('abcdefghijklmnop', 7, 93, 0, 'Boss', ?, 'Actor', NULL, ?, NULL, NULL, ?, ?)",
            rows,
        )
    with pytest.raises(MigrationVerificationError, match="no unanimous"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("invalid",)]


def test_cleanup_rolls_back_when_verification_fails(app_database):
    """Abort all changes if a trigger prevents a planned deletion."""
    update_report_table(_report("invalid", determination=0))
    with sqlite3.connect(app_database) as db:
        db.execute("CREATE TRIGGER keep_report BEFORE DELETE ON report BEGIN SELECT RAISE(IGNORE); END")
    with pytest.raises(MigrationVerificationError, match="dependent records"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("invalid",)]


def test_cleanup_rolls_back_when_limit_break_verification_fails(app_database):
    """Roll back earlier cleanup if a Limit Break update is silently skipped."""
    update_report_table(_report("invalid", determination=0))
    with sqlite3.connect(app_database) as db:
        db.executemany(
            "INSERT INTO encounter VALUES ('abcdefghijklmnop', 7, 93, 0, 'Boss', ?, 'Actor', NULL, ?, NULL, NULL, ?, ?)",
            [(100.0, 1, "Warrior", "Tank"), (105.0, 3, "LimitBreak", "Limit Break")],
        )
        db.execute("CREATE TRIGGER skip_repair BEFORE UPDATE ON encounter BEGIN SELECT RAISE(IGNORE); END")
    with pytest.raises(MigrationVerificationError, match="kill-time verification"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("invalid",)]


def test_cleanup_rolls_back_all_changes_if_repair_fails(app_database):
    """Keep reports and history intact if a later repair statement fails."""
    update_report_table(_report("invalid", determination=0))
    with sqlite3.connect(app_database) as db:
        db.execute("INSERT INTO access VALUES ('invalid', '2024-01-01')")
        db.executemany(
            "INSERT INTO encounter VALUES ('abcdefghijklmnop', 7, 93, 0, 'Boss', ?, 'Actor', NULL, ?, NULL, NULL, ?, ?)",
            [(100.0, 1, "Warrior", "Tank"), (105.0, 3, "LimitBreak", "Limit Break")],
        )
        db.execute(
            """CREATE TRIGGER reject_repair BEFORE UPDATE ON encounter
               BEGIN SELECT RAISE(ABORT, 'repair failed'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="repair failed"):
        _run_cleanup(app_database)

    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT analysis_id FROM report").fetchall() == [("invalid",)]
        assert db.execute("SELECT analysis_id FROM access").fetchall() == [("invalid",)]
        assert db.execute("SELECT kill_time FROM encounter WHERE job='LimitBreak'").fetchone() == (105.0,)
