"""Clean invalid legacy analyses and repair Limit Break encounter durations."""

import argparse
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path

from crit_app_v2.game_data import JOB_SPECS, STAT_INPUTS, Role, Stats


class MigrationVerificationError(RuntimeError):
    """A migration step could not be verified and must be rolled back."""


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
    """Verify every identified invalid player and dependent record was removed."""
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


def migrate(db: sqlite3.Connection) -> None:
    """Run and verify each cleanup step in one transaction, rolling back on error."""
    steps: tuple[
        tuple[
            Callable[[sqlite3.Connection], None], Callable[[sqlite3.Connection], None]
        ],
        ...,
    ] = (
        (_delete_invalid_analyses, _verify_invalid_analyses),
        (_repair_limit_break_times, _verify_limit_break_times),
    )
    if db.in_transaction:
        raise ValueError(
            "Migration requires a connection without an active transaction"
        )
    try:
        db.execute("BEGIN IMMEDIATE")
        for perform, verify in steps:
            perform(db)
            verify(db)
        for table in (
            "migration_invalid_players",
            "migration_invalid_parties",
            "migration_lb_times",
        ):
            db.execute(f"DROP TABLE {table}")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def main(argv: Sequence[str] | None = None) -> int:
    """Run the cleanup against an existing database supplied on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "database", type=Path, help="existing SQLite database to migrate"
    )
    args = parser.parse_args(argv)
    uri = args.database.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        migrate(db)
    print("Legacy analysis cleanup committed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
