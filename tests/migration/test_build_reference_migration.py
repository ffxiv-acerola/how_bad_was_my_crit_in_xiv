"""Tests for upgrading v2 report rows with build-reference columns."""

import sqlite3
from pathlib import Path

import pytest

from crit_app_v2.db.schema import create_tables
from migration.add_build_references import migrate


def test_build_reference_schema_upgrade_preserves_rows_and_is_repeatable(tmp_path: Path):
    """Keep existing provider IDs and add empty nullable reference columns."""
    with sqlite3.connect(tmp_path / "db.sqlite") as db:
        create_tables(db)
        db.execute("ALTER TABLE report DROP COLUMN job_build_url")
        db.execute("ALTER TABLE report DROP COLUMN job_build_index")
        db.execute("""INSERT INTO report VALUES ('a', 'r', 1, 0, 'Boss', 100, 'Warrior', 1,
          4000, 4200, 'strength', 500, 500, 'tenacity', 1500, 400, 2000, 1000, 100,
          3.0, -1, 1.05, 'legacy-id', 'etro.gg', 0, 0)""")
        db.commit()
        migrate(db)
        migrate(db)
        assert db.execute(
            "SELECT job_build_id, job_build_provider, job_build_url, job_build_index FROM report"
        ).fetchone() == ("legacy-id", "etro.gg", None, None)


def test_build_reference_schema_upgrade_rejects_incompatible_column(tmp_path: Path):
    """Roll back newly added columns when an existing column has the wrong type."""
    with sqlite3.connect(tmp_path / "db.sqlite") as db:
        create_tables(db)
        db.execute("ALTER TABLE report DROP COLUMN job_build_url")
        db.execute("ALTER TABLE report DROP COLUMN job_build_index")
        db.execute("ALTER TABLE report ADD COLUMN job_build_index TEXT")
        db.commit()
        with pytest.raises(ValueError, match="job_build_index"):
            migrate(db)
        assert "job_build_url" not in {row[1] for row in db.execute("PRAGMA table_info(report)")}


def test_build_reference_schema_upgrade_requires_v2_report_schema(tmp_path: Path):
    """Reject an unrelated database without creating or altering its tables."""
    with sqlite3.connect(tmp_path / "db.sqlite") as db:
        with pytest.raises(ValueError, match="player-ID report schema"):
            migrate(db)
