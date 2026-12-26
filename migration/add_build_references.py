"""Add provider URL and selected set columns to an existing v2 database."""

import argparse
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path


def migrate(db: sqlite3.Connection) -> None:
    """Add and verify nullable build-reference columns in one transaction."""
    if db.in_transaction:
        raise ValueError(
            "Migration requires a connection without an active transaction"
        )
    try:
        db.execute("BEGIN IMMEDIATE")
        columns = {row[1]: row for row in db.execute("PRAGMA table_info(report)")}
        if "player_id" not in columns or "player_name" in columns:
            raise ValueError("Expected the v2 player-ID report schema")
        for name, column_type in (
            ("job_build_url", "TEXT"),
            ("job_build_index", "INTEGER"),
        ):
            if name not in columns:
                db.execute(f"ALTER TABLE report ADD COLUMN {name} {column_type}")
        columns = {row[1]: row for row in db.execute("PRAGMA table_info(report)")}
        for name, column_type in (
            ("job_build_url", "TEXT"),
            ("job_build_index", "INTEGER"),
        ):
            if (
                name not in columns
                or columns[name][2].upper() != column_type
                or columns[name][3]
            ):
                raise ValueError(f"Invalid build-reference column: {name}")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def main(argv: Sequence[str] | None = None) -> int:
    """Upgrade a specified existing v2 SQLite database."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args(argv)
    with closing(
        sqlite3.connect(args.database.resolve().as_uri() + "?mode=rw", uri=True)
    ) as db:
        migrate(db)
    print("Build-reference schema migration committed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
