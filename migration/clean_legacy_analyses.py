"""Create a migrated copy of a legacy analysis database."""

import argparse
import logging
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from crit_app.db.schema import create_player_error_table, create_report_table
from crit_app.game_data import JOB_SPECS, STAT_INPUTS, Role, Stats
from crit_app.player_analysis.preparation.models import PlayerAnalysisStats

logger = logging.getLogger(__name__)

MANUAL_PLAYER_IDS = (
    ("nXQt8a4MFNbzZWhp", 2, "Cold Brew", "Sage", 5),
    ("nXQt8a4MFNbzZWhp", 2, "Cold Brew", "BlackMage", 6),
)


class MigrationVerificationError(RuntimeError):
    """A migration step could not be verified and must be rolled back."""


def _log_rows(db: sqlite3.Connection, operation: str, query: str) -> None:
    """Log each planned change with column names while the transaction is open."""
    if not logger.isEnabledFor(logging.INFO):
        return
    cursor = db.execute(query)
    columns = tuple(description[0] for description in cursor.description or ())
    count = 0
    for row in cursor:
        logger.info("PENDING %s %s", operation, dict(zip(columns, row, strict=True)))
        count += 1
    logger.info("PENDING %s count=%d", operation, count)


def _remove_duplicate_robin(db: sqlite3.Connection) -> None:
    """Remove the reviewed extra actor from Robin's legacy encounter roster."""
    db.execute("""CREATE TEMP TABLE migration_preserved_robin AS
        SELECT * FROM encounter WHERE report_id = '8qt9QmFYT7BwzHPD'
        AND fight_id = 61 AND player_id = 1612""")
    row = db.execute("""SELECT player_name, player_server, job, role, pet_ids FROM encounter
        WHERE report_id = '8qt9QmFYT7BwzHPD' AND fight_id = 61 AND player_id = 21""").fetchone()
    if row is None:
        return
    counterpart = db.execute(
        """SELECT player_name, player_server, job, role FROM migration_preserved_robin"""
    ).fetchone()
    if (
        row != ("Robin Zeyeh'zi", "Behemoth", "Viper", "Melee", None)
        or counterpart != row[:4]
    ):
        raise MigrationVerificationError(
            "Robin duplicate does not match the reviewed roster"
        )
    if db.execute(
        """SELECT 1 FROM report WHERE report_id = '8qt9QmFYT7BwzHPD'
        AND fight_id = 61 AND player_name = ? LIMIT 1""",
        (row[0],),
    ).fetchone():
        raise MigrationVerificationError(
            "Robin duplicate has a saved analysis requiring review"
        )
    _log_rows(
        db,
        "delete_duplicate_actor",
        """SELECT * FROM encounter
        WHERE report_id = '8qt9QmFYT7BwzHPD' AND fight_id = 61 AND player_id = 21""",
    )
    db.execute(
        "DELETE FROM encounter WHERE report_id = ? AND fight_id = ? AND player_id = ?",
        ("8qt9QmFYT7BwzHPD", 61, 21),
    )


def _verify_duplicate_robin(db: sqlite3.Connection) -> None:
    """Verify the extra actor is gone and the retained roster row is unchanged."""
    if db.execute(
        "SELECT 1 FROM encounter WHERE report_id = ? AND fight_id = ? AND player_id = ?",
        ("8qt9QmFYT7BwzHPD", 61, 21),
    ).fetchone():
        raise MigrationVerificationError("Robin duplicate actor was not removed")
    if db.execute("""SELECT * FROM migration_preserved_robin EXCEPT SELECT * FROM encounter
        WHERE report_id = '8qt9QmFYT7BwzHPD' AND fight_id = 61 AND player_id = 1612""").fetchone():
        raise MigrationVerificationError("Robin retained actor changed during cleanup")


def _delete_invalid_analyses(db: sqlite3.Connection) -> None:
    """Delete invalid player analyses and party analyses that reference them."""
    columns = {
        Stats.MAIN_STAT: "main_stat_pre_bonus",
        Stats.DETERMINATION: "determination",
        Stats.SPEED_STAT: "speed",
        Stats.CRITICAL_HIT: "critical_hit",
        Stats.DIRECT_HIT: "direct_hit",
        Stats.WEAPON_DAMAGE: "weapon_damage",
    }
    conditions = [f"{column} NOT BETWEEN ? AND ?" for column in columns.values()]
    parameters: list[object] = []
    for stat in columns:
        limits = STAT_INPUTS[stat]
        parameters.extend((limits.lower, limits.upper))
    tanks = [spec.fflogs_name for spec in JOB_SPECS.values() if spec.role is Role.TANK]
    placeholders = ", ".join("?" for _ in tanks)
    conditions.append(
        f"(job IN ({placeholders}) AND (secondary_stat_pre_bonus IS NULL "
        "OR secondary_stat_pre_bonus NOT BETWEEN ? AND ?))"
    )
    limits = STAT_INPUTS[Stats.TENACITY]
    parameters.extend((*tanks, limits.lower, limits.upper))
    db.execute(
        "CREATE TEMP TABLE migration_invalid_players (analysis_id TEXT PRIMARY KEY)"
    )
    db.execute(
        "INSERT INTO migration_invalid_players SELECT analysis_id FROM report WHERE "
        + " OR ".join(conditions),
        parameters,
    )
    db.execute(
        "CREATE TEMP TABLE migration_invalid_parties (analysis_id TEXT PRIMARY KEY)"
    )
    references = " OR ".join(
        f"analysis_id_{index} IN (SELECT analysis_id FROM migration_invalid_players)"
        for index in range(1, 9)
    )
    db.execute(
        "INSERT INTO migration_invalid_parties SELECT party_analysis_id FROM party_report WHERE "
        + references
    )
    _log_rows(
        db,
        "delete_report",
        """SELECT r.analysis_id, r.report_id, r.fight_id,
        r.player_name, r.job, r.main_stat_pre_bonus, r.determination, r.speed,
        r.critical_hit, r.direct_hit, r.weapon_damage, r.secondary_stat_pre_bonus
        FROM report r JOIN migration_invalid_players p USING (analysis_id)
        ORDER BY r.analysis_id""",
    )
    _log_rows(
        db,
        "delete_party_report",
        """SELECT p.* FROM party_report p
        JOIN migration_invalid_parties i ON i.analysis_id = p.party_analysis_id
        ORDER BY p.party_analysis_id""",
    )
    _log_rows(
        db,
        "delete_access",
        """SELECT analysis_id, access_datetime FROM access
        WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players)
           OR analysis_id IN (SELECT analysis_id FROM migration_invalid_parties)
        ORDER BY analysis_id, access_datetime""",
    )
    _log_rows(
        db,
        "delete_creation",
        """SELECT c.analysis_id, c.creation_ts
        FROM creation_player_analysis c JOIN migration_invalid_players p USING (analysis_id)
        ORDER BY c.analysis_id""",
    )
    db.execute(
        "DELETE FROM access WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players) "
        "OR analysis_id IN (SELECT analysis_id FROM migration_invalid_parties)"
    )
    db.execute(
        "DELETE FROM creation_player_analysis WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players)"
    )
    db.execute(
        "DELETE FROM party_report WHERE party_analysis_id IN (SELECT analysis_id FROM migration_invalid_parties)"
    )
    db.execute(
        "DELETE FROM report WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players)"
    )


def _verify_invalid_analyses(db: sqlite3.Connection) -> None:
    """Verify deletion and validate every retained report's analysis stats."""
    checks = (
        "SELECT 1 FROM report WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players)",
        "SELECT 1 FROM creation_player_analysis WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players)",
        "SELECT 1 FROM party_report WHERE party_analysis_id IN (SELECT analysis_id FROM migration_invalid_parties)",
        "SELECT 1 FROM access WHERE analysis_id IN (SELECT analysis_id FROM migration_invalid_players) OR analysis_id IN (SELECT analysis_id FROM migration_invalid_parties)",
    )
    if any(db.execute(query).fetchone() for query in checks):
        raise MigrationVerificationError(
            "Invalid analysis cleanup left dependent records behind"
        )
    jobs = {spec.fflogs_name: job for job, spec in JOB_SPECS.items()}
    rows = db.execute("""SELECT analysis_id, job, party_bonus, main_stat_pre_bonus,
        determination, speed, critical_hit, direct_hit, weapon_damage, secondary_stat_pre_bonus
        FROM report ORDER BY analysis_id""")
    for (
        analysis_id,
        job_name,
        bonus,
        main_stat,
        det,
        speed,
        crit,
        direct,
        weapon,
        secondary,
    ) in rows:
        job = jobs.get(job_name)
        if job is None:
            raise MigrationVerificationError(
                f"Retained analysis {analysis_id} has unknown job {job_name!r}"
            )
        role = JOB_SPECS[job].role
        try:
            PlayerAnalysisStats.model_validate(
                {
                    "job": job,
                    "party_bonus": bonus,
                    "build": {
                        "role": role,
                        "stats": {
                            "main_stat": main_stat,
                            "determination": det,
                            "speed_stat": speed,
                            "critical_hit": crit,
                            "direct_hit": direct,
                            "weapon_damage": weapon,
                            "tenacity": secondary if role is Role.TANK else None,
                        },
                    },
                }
            )
        except ValidationError as error:
            raise MigrationVerificationError(
                f"Retained analysis {analysis_id} failed stat validation: {error.errors()[0]['msg']}"
            ) from error


def _repair_limit_break_times(db: sqlite3.Connection) -> None:
    """Repair Limit Break durations only where all playable rows agree."""
    db.execute(
        """CREATE TEMP TABLE migration_lb_times AS
        SELECT lb.report_id, lb.fight_id, lb.player_id, MIN(p.kill_time) AS kill_time,
               COUNT(p.player_id) AS players, MAX(p.kill_time) AS max_kill_time
        FROM encounter lb LEFT JOIN encounter p
          ON p.report_id = lb.report_id AND p.fight_id = lb.fight_id
          AND p.job != 'LimitBreak' AND p.role != 'Limit Break'
        WHERE lb.job = 'LimitBreak' AND lb.role = 'Limit Break'
        GROUP BY lb.report_id, lb.fight_id, lb.player_id"""
    )
    if db.execute(
        "SELECT 1 FROM migration_lb_times WHERE players = 0 OR kill_time != max_kill_time LIMIT 1"
    ).fetchone():
        raise MigrationVerificationError(
            "Limit Break fight has no unanimous playable-player kill time"
        )
    _log_rows(
        db,
        "repair_limit_break",
        """SELECT lb.report_id, lb.fight_id, lb.player_id,
        lb.kill_time AS old_kill_time, t.kill_time AS new_kill_time
        FROM encounter lb JOIN migration_lb_times t
          ON t.report_id = lb.report_id AND t.fight_id = lb.fight_id AND t.player_id = lb.player_id
        WHERE lb.kill_time != t.kill_time ORDER BY lb.report_id, lb.fight_id, lb.player_id""",
    )
    db.execute(
        """UPDATE encounter AS lb SET kill_time = (
            SELECT t.kill_time FROM migration_lb_times t
            WHERE t.report_id = lb.report_id AND t.fight_id = lb.fight_id AND t.player_id = lb.player_id
        ) WHERE EXISTS (
            SELECT 1 FROM migration_lb_times t
            WHERE t.report_id = lb.report_id AND t.fight_id = lb.fight_id AND t.player_id = lb.player_id
              AND t.kill_time != lb.kill_time
        )"""
    )


def _verify_limit_break_times(db: sqlite3.Connection) -> None:
    """Verify every planned Limit Break row still exists and has the agreed time."""
    if db.execute(
        """SELECT 1 FROM migration_lb_times t LEFT JOIN encounter lb
        ON lb.report_id = t.report_id AND lb.fight_id = t.fight_id AND lb.player_id = t.player_id
        WHERE lb.player_id IS NULL OR lb.job != 'LimitBreak' OR lb.role != 'Limit Break'
           OR lb.kill_time != t.kill_time LIMIT 1"""
    ).fetchone():
        raise MigrationVerificationError("Limit Break kill-time verification failed")


def _migrate_player_ids(db: sqlite3.Connection) -> None:
    """Resolve legacy names and rebuild reports with required player IDs."""
    columns = [row[1] for row in db.execute("PRAGMA table_info(report)")]
    if "player_name" not in columns:
        raise MigrationVerificationError(
            "Expected the legacy report schema with player_name"
        )
    db.execute("""CREATE TEMP TABLE migration_manual_player_ids (
        report_id TEXT NOT NULL, fight_id INTEGER NOT NULL, player_name TEXT NOT NULL,
        job TEXT NOT NULL, player_id INTEGER NOT NULL,
        PRIMARY KEY (report_id, fight_id, player_name, job))""")
    db.executemany(
        "INSERT INTO migration_manual_player_ids VALUES (?, ?, ?, ?, ?)",
        MANUAL_PLAYER_IDS,
    )
    db.execute("""CREATE TEMP TABLE migration_resolved_player_ids AS
        SELECT r.analysis_id, COALESCE(m.player_id,
            CASE WHEN COUNT(e.player_id) = 1 THEN MIN(e.player_id) END) AS player_id
        FROM report r
        LEFT JOIN encounter e ON e.report_id = r.report_id AND e.fight_id = r.fight_id
            AND e.player_name = r.player_name
        LEFT JOIN migration_manual_player_ids m ON m.report_id = r.report_id
            AND m.fight_id = r.fight_id AND m.player_name = r.player_name AND m.job = r.job
        GROUP BY r.analysis_id""")
    unresolved = db.execute("""SELECT r.analysis_id, r.report_id, r.fight_id, r.player_name, r.job
        FROM report r JOIN migration_resolved_player_ids x USING (analysis_id)
        LEFT JOIN encounter e ON e.report_id = r.report_id AND e.fight_id = r.fight_id
            AND e.player_id = x.player_id AND e.player_name = r.player_name AND e.job = r.job
        WHERE x.player_id IS NULL OR e.player_id IS NULL ORDER BY r.analysis_id""").fetchall()
    if unresolved:
        raise MigrationVerificationError(
            f"Unresolved or invalid player mappings: {unresolved}"
        )
    if (
        db.execute("SELECT COUNT(*) FROM report").fetchone()[0]
        != db.execute("SELECT COUNT(*) FROM migration_resolved_player_ids").fetchone()[
            0
        ]
    ):
        raise MigrationVerificationError("Player mapping does not cover every report")
    extra_schema = db.execute(
        "SELECT type, name FROM sqlite_master WHERE tbl_name = 'report' "
        "AND type IN ('index', 'trigger') AND sql IS NOT NULL"
    ).fetchall()
    if extra_schema:
        raise MigrationVerificationError(
            f"Report has indexes or triggers requiring migration: {extra_schema}"
        )
    _log_rows(
        db,
        "assign_player_id",
        """SELECT r.analysis_id, r.report_id, r.fight_id,
        r.player_name, r.job, x.player_id,
        CASE WHEN m.player_id IS NULL THEN 'unique_name' ELSE 'manual' END AS source
        FROM report r JOIN migration_resolved_player_ids x USING (analysis_id)
        LEFT JOIN migration_manual_player_ids m ON m.report_id = r.report_id
          AND m.fight_id = r.fight_id AND m.player_name = r.player_name AND m.job = r.job
        ORDER BY r.analysis_id""",
    )
    logger.info(
        "PENDING report schema: replace player_name with player_id INTEGER NOT NULL"
    )
    db.execute("ALTER TABLE report RENAME TO migration_original_report")
    db.execute(create_report_table)
    new_columns = [row[1] for row in db.execute("PRAGMA table_info(report)")]
    new_optional_columns = {"job_build_url", "job_build_index"}
    if set(columns) - {"player_name"} != set(new_columns) - {"player_id"} - (
        new_optional_columns - set(columns)
    ):
        raise MigrationVerificationError(
            "Legacy report columns do not match the target schema"
        )
    select_columns = [
        "x.player_id"
        if column == "player_id"
        else f"r.{column}"
        if column in columns
        else "NULL"
        for column in new_columns
    ]
    db.execute(
        f"INSERT INTO report ({', '.join(new_columns)}) SELECT {', '.join(select_columns)} "
        "FROM migration_original_report r JOIN migration_resolved_player_ids x USING (analysis_id)"
    )


def _verify_player_ids(db: sqlite3.Connection) -> None:
    """Verify rebuilt reports retain every original value and resolved identity."""
    columns = [
        row[1]
        for row in db.execute("PRAGMA table_info(migration_original_report)")
        if row[1] != "player_name"
    ]
    old_values = ", ".join(f"o.{name}" for name in columns)
    new_values = ", ".join(f"n.{name}" for name in columns)
    if (
        db.execute(
            f"SELECT {old_values}, x.player_id FROM migration_original_report o JOIN migration_resolved_player_ids x USING (analysis_id) EXCEPT SELECT {new_values}, n.player_id FROM report n"
        ).fetchone()
        or db.execute("SELECT COUNT(*) FROM report").fetchone()[0]
        != db.execute("SELECT COUNT(*) FROM migration_original_report").fetchone()[0]
    ):
        raise MigrationVerificationError("Rebuilt reports differ from original records")
    for name in ("job_build_url", "job_build_index"):
        if (
            name not in columns
            and db.execute(
                f"SELECT 1 FROM report WHERE {name} IS NOT NULL LIMIT 1"
            ).fetchone()
        ):
            raise MigrationVerificationError(
                "New build-reference columns must be empty for legacy reports"
            )
    info = {row[1]: row for row in db.execute("PRAGMA table_info(report)")}
    if (
        "player_name" in info
        or "player_id" not in info
        or info["player_id"][2].upper() != "INTEGER"
        or not info["player_id"][3]
    ):
        raise MigrationVerificationError("Rebuilt report player ID schema is invalid")
    db.execute("DROP TABLE migration_original_report")


def _flag_legacy_results(db: sqlite3.Connection) -> None:
    """Require all retained legacy calculations to be rebuilt as v2 results."""
    db.execute("UPDATE report SET redo_rotation_flag = 1, redo_dps_pdf_flag = 1")
    db.execute("UPDATE party_report SET redo_analysis_flag = 1")


def _verify_legacy_results_flagged(db: sqlite3.Connection) -> None:
    """Verify every retained player and party calculation is flagged."""
    if (
        db.execute(
            "SELECT 1 FROM report WHERE redo_rotation_flag != 1 OR redo_dps_pdf_flag != 1 LIMIT 1"
        ).fetchone()
        or db.execute(
            "SELECT 1 FROM party_report WHERE redo_analysis_flag != 1 LIMIT 1"
        ).fetchone()
    ):
        raise MigrationVerificationError("Legacy calculation flags were not set")


def _upgrade_error_tables(db: sqlite3.Connection) -> None:
    """Rebuild player errors with the v2 schema and remove obsolete archives."""
    if db.execute(
        "SELECT 1 FROM error_player_analysis WHERE error_active IS NULL LIMIT 1"
    ).fetchone():
        raise MigrationVerificationError("Cannot migrate null error_active values")
    extra_schema = db.execute(
        "SELECT type, name FROM sqlite_master WHERE tbl_name = 'error_player_analysis' "
        "AND type IN ('index', 'trigger') AND sql IS NOT NULL"
    ).fetchall()
    if extra_schema:
        raise MigrationVerificationError(
            f"Player errors have indexes or triggers requiring migration: {extra_schema}"
        )
    old_columns = [
        row[1] for row in db.execute("PRAGMA table_info(error_player_analysis)")
    ]
    db.execute(
        "ALTER TABLE error_player_analysis RENAME TO migration_original_player_errors"
    )
    db.execute(create_player_error_table)
    new_columns = [
        row[1] for row in db.execute("PRAGMA table_info(error_player_analysis)")
    ]
    if set(old_columns) != set(new_columns):
        raise MigrationVerificationError(
            "Player error columns do not match the target schema"
        )
    columns = ", ".join(new_columns)
    db.execute(
        f"INSERT INTO error_player_analysis ({columns}) SELECT {columns} FROM migration_original_player_errors"
    )
    db.execute("DROP TABLE IF EXISTS error_player_analysis_old")
    db.execute("DROP TABLE IF EXISTS error_party_analysis_old")


def _verify_error_tables(db: sqlite3.Connection) -> None:
    """Verify error records and schema before discarding the original table."""
    columns = ", ".join(
        row[1] for row in db.execute("PRAGMA table_info(error_player_analysis)")
    )
    if (
        db.execute(
            f"SELECT {columns} FROM migration_original_player_errors EXCEPT SELECT {columns} FROM error_player_analysis"
        ).fetchone()
        or db.execute(
            "SELECT COUNT(*) FROM migration_original_player_errors"
        ).fetchone()[0]
        != db.execute("SELECT COUNT(*) FROM error_player_analysis").fetchone()[0]
    ):
        raise MigrationVerificationError(
            "Rebuilt player errors differ from original records"
        )
    info = {
        row[1]: row for row in db.execute("PRAGMA table_info(error_player_analysis)")
    }
    if (
        not info["error_active"][3]
        or db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name IN ('error_player_analysis_old', 'error_party_analysis_old')"
        ).fetchone()
    ):
        raise MigrationVerificationError("Error table schema verification failed")
    db.execute("DROP TABLE migration_original_player_errors")


def migrate(db: sqlite3.Connection) -> None:
    """Run and verify each cleanup step in one transaction, rolling back on error."""
    steps: tuple[
        tuple[
            Callable[[sqlite3.Connection], None], Callable[[sqlite3.Connection], None]
        ],
        ...,
    ] = (
        (_remove_duplicate_robin, _verify_duplicate_robin),
        (_delete_invalid_analyses, _verify_invalid_analyses),
        (_repair_limit_break_times, _verify_limit_break_times),
        (_migrate_player_ids, _verify_player_ids),
        (_flag_legacy_results, _verify_legacy_results_flagged),
        (_upgrade_error_tables, _verify_error_tables),
    )
    if db.in_transaction:
        raise ValueError(
            "Migration requires a connection without an active transaction"
        )
    try:
        db.execute("BEGIN IMMEDIATE")
        logger.info(
            "Migration transaction started; PENDING changes are not yet committed"
        )
        for perform, verify in steps:
            perform(db)
            verify(db)
            logger.info("Verified migration step %s (pending commit)", perform.__name__)
        for table in (
            "migration_preserved_robin",
            "migration_invalid_players",
            "migration_invalid_parties",
            "migration_lb_times",
            "migration_manual_player_ids",
            "migration_resolved_player_ids",
        ):
            db.execute(f"DROP TABLE {table}")
        db.commit()
        logger.info("Migration transaction committed; PENDING changes were applied")
    except BaseException:
        db.rollback()
        logger.exception(
            "Migration transaction rolled back; PENDING changes were not applied"
        )
        raise


def main(argv: Sequence[str] | None = None) -> int:
    """Publish a verified SQLite backup without overwriting an existing file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="existing SQLite database to read")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="new database path (default: NAME-migrated.EXT)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    source = args.database
    output = args.output or source.with_name(f"{source.stem}-migrated{source.suffix}")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)

    uri = source.resolve().as_uri() + "?mode=ro"
    with TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / "migration.db"
        with closing(sqlite3.connect(staged)) as db:
            with closing(sqlite3.connect(uri, uri=True)) as original:
                original.backup(db)
            migrate(db)
        # Publish atomically, even if another process created the output meanwhile.
        output.hardlink_to(staged)
    print(f"Migrated database created at {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
