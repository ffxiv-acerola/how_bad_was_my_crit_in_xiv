"""Tests for the transactional legacy-analysis cleanup."""

import logging
import sqlite3
from pathlib import Path

import pytest

from crit_app.db import connection
from crit_app.db.schema import create_player_error_table, create_report_table, create_tables
from crit_app.game_data import JOB_SPECS, STAT_INPUTS, Job, Role, Stats
from migration.clean_legacy_analyses import MigrationVerificationError, main, migrate


@pytest.fixture
def app_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Create the production schema in an isolated temporary database."""
    database_path = tmp_path / "test.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    with sqlite3.connect(database_path) as db:
        create_tables(db)
        db.execute("DROP TABLE report")
        legacy = create_report_table.replace("player_id INTEGER NOT NULL", "player_name TEXT NOT NULL")
        legacy = legacy.replace("    job_build_url TEXT,\n    job_build_index INTEGER,\n", "")
        db.execute(legacy)
        db.execute("DROP TABLE error_player_analysis")
        db.execute(create_player_error_table.replace("error_active INTEGER NOT NULL", "error_active INTEGER"))
    return database_path


def _report(analysis_id: str, **overrides: object) -> dict[str, object]:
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
        "redo_dps_pdf_flag": 0,
        "redo_rotation_flag": 0,
    }
    data.update(overrides)
    return data


def update_report_table(record: dict[str, object]) -> None:
    """Insert a legacy report and its player for retained cleanup fixtures."""
    with sqlite3.connect(connection.DB_URI) as db:
        columns = list(record)
        db.execute(
            f"INSERT INTO report ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
            tuple(record.values()),
        )
        if record["analysis_id"] in ("valid", "healer"):
            db.execute(
                "INSERT INTO encounter VALUES (?, ?, 93, 0, 'Boss', 100, ?, NULL, 900, NULL, NULL, ?, 'Tank')",
                (record["report_id"], record["fight_id"], record["player_name"], record["job"]),
            )


def _run_cleanup(path: Path) -> None:
    """Execute the migration against a temporary production-schema DB."""
    with sqlite3.connect(path) as db:
        migrate(db)


def test_cli_migrates_a_copy(app_database: Path):
    """The default output contains migrated data and the source stays byte-identical."""
    update_report_table(_report("valid"))
    original = app_database.read_bytes()
    assert main([str(app_database)]) == 0
    assert app_database.read_bytes() == original
    with sqlite3.connect(app_database.with_name("test-migrated.db")) as db:
        assert db.execute("SELECT player_id, redo_rotation_flag FROM report").fetchone() == (900, 1)


def test_cli_preserves_existing_output(app_database: Path):
    """An explicit destination cannot overwrite an existing file."""
    output = app_database.with_name("existing.db")
    output.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        main([str(app_database), "--output", str(output)])
    assert output.read_bytes() == b"existing"


def test_cli_discards_failed_copy(app_database: Path):
    """An unresolved player leaves no migrated database and preserves the source."""
    update_report_table(_report("missing"))
    original = app_database.read_bytes()
    with pytest.raises(MigrationVerificationError):
        main([str(app_database)])
    assert app_database.read_bytes() == original
    assert not app_database.with_name("test-migrated.db").exists()


def _seed_split_robin(database):
    """Insert the two known Viper roster entries for the affected fight."""
    with sqlite3.connect(database) as db:
        db.executemany(
            "INSERT INTO encounter VALUES (?, 61, 93, 0, 'Boss', 100, ?, 'Behemoth', ?, NULL, NULL, 'Viper', 'Melee')",
            [("8qt9QmFYT7BwzHPD", "Robin Zeyeh'zi", player_id) for player_id in (21, 1612)],
        )


def test_migration_flags_retained_analyses_for_recomputation(app_database):
    """Flag every retained player and party result regardless of its old flags."""
    update_report_table(_report("valid"))
    with sqlite3.connect(app_database) as db:
        db.execute(
            "INSERT INTO party_report VALUES ('party', 'abcdefghijklmnop', 7, 0, 'valid', 'p2', 'p3', 'p4', NULL, NULL, NULL, NULL, 0)"
        )
    _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT redo_rotation_flag, redo_dps_pdf_flag FROM report").fetchone() == (1, 1)
        assert db.execute("SELECT redo_analysis_flag FROM party_report").fetchone() == (1,)


def test_migration_upgrades_errors_and_drops_archives(app_database):
    """Preserve current errors, enforce their active flag, and remove old archives."""
    with sqlite3.connect(app_database) as db:
        columns = db.execute("PRAGMA table_info(error_player_analysis)").fetchall()
        values = [1 if row[2] in ("INTEGER", "REAL") else "value" for row in columns]
        db.execute(f"INSERT INTO error_player_analysis VALUES ({', '.join('?' for _ in values)})", values)
        before = db.execute("SELECT * FROM error_player_analysis").fetchall()
        for name in ("error_player_analysis_old", "error_party_analysis_old"):
            db.execute(f"CREATE TABLE {name} (value TEXT)")
            db.execute(f"INSERT INTO {name} VALUES ('archive')")
    _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT * FROM error_player_analysis").fetchall() == before
        info = {row[1]: row for row in db.execute("PRAGMA table_info(error_player_analysis)")}
        assert info["error_active"][3] == 1
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('error_player_analysis_old', 'error_party_analysis_old')"
        ).fetchall()


def test_migration_rejects_null_error_active_without_losing_data(app_database):
    """Reject ambiguous null error status and roll back all earlier changes."""
    update_report_table(_report("valid"))
    with sqlite3.connect(app_database) as db:
        columns = db.execute("PRAGMA table_info(error_player_analysis)").fetchall()
        values = [
            None if row[1] == "error_active" else 1 if row[2] in ("INTEGER", "REAL") else "value" for row in columns
        ]
        db.execute(f"INSERT INTO error_player_analysis VALUES ({', '.join('?' for _ in values)})", values)
        db.execute("CREATE TABLE error_party_analysis_old (value TEXT)")
    with pytest.raises(MigrationVerificationError, match="error_active"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert "player_name" in {row[1] for row in db.execute("PRAGMA table_info(report)")}
        assert db.execute("SELECT error_active FROM error_player_analysis").fetchone() == (None,)
        assert db.execute("SELECT name FROM sqlite_master WHERE name = 'error_party_analysis_old'").fetchone()


def test_migration_removes_only_known_duplicate_robin(app_database, caplog):
    """Remove Robin actor 21 while preserving actor 1612 and other rows."""
    _seed_split_robin(app_database)
    with caplog.at_level(logging.INFO, logger="migration.clean_legacy_analyses"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT player_id FROM encounter ORDER BY player_id").fetchall() == [(1612,)]
    assert "PENDING delete_duplicate_actor" in caplog.text
    assert "'player_id': 21" in caplog.text


@pytest.mark.parametrize(
    "case",
    ["missing-counterpart", "mismatched-actor", "saved-analysis", "ignored-delete"],
    ids=["missing-counterpart", "mismatched-actor", "saved-analysis", "ignored-delete"],
)
def test_migration_aborts_unsafe_robin_cleanup(app_database, case):
    """Roll back when the reviewed actor identity or deletion cannot be verified."""
    _seed_split_robin(app_database)
    if case == "saved-analysis":
        update_report_table(
            _report(
                "robin",
                report_id="8qt9QmFYT7BwzHPD",
                fight_id=61,
                player_name="Robin Zeyeh'zi",
                job="Viper",
                secondary_stat_pre_bonus=None,
            )
        )
    with sqlite3.connect(app_database) as db:
        if case == "missing-counterpart":
            db.execute("DELETE FROM encounter WHERE player_id = 1612")
        elif case == "mismatched-actor":
            db.execute("UPDATE encounter SET player_name = 'Other' WHERE player_id = 21")
        elif case == "ignored-delete":
            db.execute(
                "CREATE TRIGGER keep_robin BEFORE DELETE ON encounter WHEN old.player_id=21 BEGIN SELECT RAISE(IGNORE); END"
            )
    with pytest.raises(MigrationVerificationError, match="Robin"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT count(*) FROM encounter WHERE player_id=21").fetchone()[0] == 1


def test_migration_resolves_unique_and_manual_cold_brew_players(app_database, caplog):
    """Map unique names and use the reviewed IDs for both Cold Brew jobs."""
    update_report_table(_report("valid"))
    with sqlite3.connect(app_database) as db:
        db.execute("UPDATE report SET job_build_id='old-id', job_build_provider='etro.gg' WHERE analysis_id='valid'")
    for analysis_id, job in (("sage", "Sage"), ("black-mage", "BlackMage")):
        update_report_table(
            _report(
                analysis_id,
                report_id="nXQt8a4MFNbzZWhp",
                fight_id=2,
                player_name="Cold Brew",
                job=job,
                secondary_stat_pre_bonus=None,
            )
        )
    with sqlite3.connect(app_database) as db:
        db.executemany(
            "INSERT INTO encounter VALUES ('nXQt8a4MFNbzZWhp', 2, 93, 0, 'Boss', 100, 'Cold Brew', 'Jenova', ?, NULL, NULL, ?, ?)",
            [(5, "Sage", "Healer"), (6, "BlackMage", "Magical Ranged")],
        )
    with caplog.at_level(logging.INFO, logger="migration.clean_legacy_analyses"):
        _run_cleanup(app_database)
    assert "'player_id': 5, 'source': 'manual'" in caplog.text
    assert "'player_id': 6, 'source': 'manual'" in caplog.text
    with sqlite3.connect(app_database) as db:
        assert dict(db.execute("SELECT analysis_id, player_id FROM report")) == {
            "valid": 900,
            "sage": 5,
            "black-mage": 6,
        }
        info = {row[1]: row for row in db.execute("PRAGMA table_info(report)")}
        assert "player_name" not in info
        assert info["player_id"][2:4] == ("INTEGER", 1)
        assert db.execute(
            "SELECT job_build_id, job_build_provider, job_build_url, job_build_index FROM report WHERE analysis_id='valid'"
        ).fetchone() == ("old-id", "etro.gg", None, None)


def test_migration_logs_specific_changes_and_commit(app_database, caplog):
    """Log deleted records, repaired durations, resolved IDs, and final commit."""
    update_report_table(_report("invalid", determination=0))
    update_report_table(_report("valid"))
    with sqlite3.connect(app_database) as db:
        db.execute("INSERT INTO access VALUES ('invalid', '2024-01-01')")
        db.execute("INSERT INTO creation_player_analysis VALUES ('invalid', '2024-01-01')")
        db.execute(
            "INSERT INTO party_report VALUES ('party', 'abcdefghijklmnop', 7, 0, 'invalid', 'p2', 'p3', 'p4', NULL, NULL, NULL, NULL, 0)"
        )
        db.execute("INSERT INTO access VALUES ('party', '2024-01-01')")
        db.execute(
            "INSERT INTO encounter VALUES ('abcdefghijklmnop', 7, 93, 0, 'Boss', 105, 'Limit Break', NULL, 901, NULL, NULL, 'LimitBreak', 'Limit Break')"
        )
    with caplog.at_level(logging.INFO, logger="migration.clean_legacy_analyses"):
        _run_cleanup(app_database)
    logs = caplog.text
    assert "PENDING delete_report {'analysis_id': 'invalid'" in logs
    assert "PENDING delete_party_report {'party_analysis_id': 'party'" in logs
    assert "PENDING delete_access count=2" in logs
    assert "PENDING delete_creation count=1" in logs
    assert "'old_kill_time': 105.0, 'new_kill_time': 100.0" in logs
    assert "'player_id': 900, 'source': 'unique_name'" in logs
    assert "report schema: replace player_name" in logs
    assert "transaction committed" in logs


def test_migration_logs_rollback_without_claiming_changes_committed(app_database, caplog):
    """Mark logged pending changes as rolled back after a later failure."""
    update_report_table(_report("invalid", determination=0))
    update_report_table(_report("unresolved"))
    with caplog.at_level(logging.INFO, logger="migration.clean_legacy_analyses"):
        with pytest.raises(MigrationVerificationError):
            _run_cleanup(app_database)
    assert "PENDING delete_report {'analysis_id': 'invalid'" in caplog.text
    assert "transaction rolled back; PENDING changes were not applied" in caplog.text
    assert "transaction committed" not in caplog.text


@pytest.mark.parametrize(
    "case", ["missing", "ambiguous", "wrong-job", "bad-manual"], ids=["missing", "ambiguous", "wrong-job", "bad-manual"]
)
def test_migration_rejects_unresolved_identity_and_rolls_back(app_database, monkeypatch, case):
    """Reject unresolved or incorrect identity mappings without deleting prior data."""
    import migration.clean_legacy_analyses as migration

    update_report_table(_report("invalid", determination=0))
    update_report_table(_report("unresolved"))
    with sqlite3.connect(app_database) as db:
        if case != "missing":
            job = "WhiteMage" if case == "wrong-job" else "Warrior"
            db.execute(
                "INSERT INTO encounter VALUES ('abcdefghijklmnop', 7, 93, 0, 'Boss', 100, 'Player', NULL, 1, NULL, NULL, ?, 'Tank')",
                (job,),
            )
        if case == "ambiguous":
            db.execute(
                "INSERT INTO encounter VALUES ('abcdefghijklmnop', 7, 93, 0, 'Boss', 100, 'Player', NULL, 2, NULL, NULL, 'Warrior', 'Tank')"
            )
    if case == "bad-manual":
        monkeypatch.setattr(migration, "MANUAL_PLAYER_IDS", (("abcdefghijklmnop", 7, "Player", "Warrior", 999),))
    with pytest.raises(MigrationVerificationError, match="Unresolved or invalid player mappings"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert {row[0] for row in db.execute("SELECT analysis_id FROM report")} == {"invalid", "unresolved"}
        assert "player_name" in {row[1] for row in db.execute("PRAGMA table_info(report)")}


def test_migration_rolls_back_table_rebuild_when_verification_fails(app_database, monkeypatch):
    """Restore the original schema and earlier deletions on verification failure."""
    import migration.clean_legacy_analyses as migration

    update_report_table(_report("invalid", determination=0))
    update_report_table(_report("valid"))

    def fail_verification(_db):
        """Simulate a failed check after rebuilding the report table."""
        raise MigrationVerificationError("verification failed")

    monkeypatch.setattr(migration, "_verify_player_ids", fail_verification)
    with pytest.raises(MigrationVerificationError, match="verification failed"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert {row[0] for row in db.execute("SELECT analysis_id FROM report")} == {"invalid", "valid"}
        assert "player_name" in {row[1] for row in db.execute("PRAGMA table_info(report)")}


def test_migration_rejects_report_indexes_before_rebuild(app_database):
    """Avoid silently discarding an unhandled report index during the rebuild."""
    with sqlite3.connect(app_database) as db:
        db.execute("CREATE INDEX report_job_index ON report(job)")
    with pytest.raises(MigrationVerificationError, match="indexes or triggers"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name = 'report_job_index'").fetchone()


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
    """Use unanimous playable-player kill times."""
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


def test_cleanup_revalidates_retained_reports_with_domain_model(app_database):
    """Roll back when a retained report fails the saved-analysis stat validator."""
    update_report_table(_report("invalid", determination=0))
    update_report_table(_report("valid"))
    with sqlite3.connect(app_database) as db:
        db.execute(
            "CREATE TRIGGER corrupt_retained AFTER DELETE ON report "
            "BEGIN UPDATE report SET determination = 0 WHERE analysis_id = 'valid'; END"
        )
    with pytest.raises(MigrationVerificationError, match="valid.*determination"):
        _run_cleanup(app_database)
    with sqlite3.connect(app_database) as db:
        assert db.execute("SELECT determination FROM report WHERE analysis_id = 'valid'").fetchone() == (
            STAT_INPUTS[Stats.DETERMINATION].lower,
        )
        assert db.execute("SELECT analysis_id FROM report WHERE analysis_id = 'invalid'").fetchone()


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
