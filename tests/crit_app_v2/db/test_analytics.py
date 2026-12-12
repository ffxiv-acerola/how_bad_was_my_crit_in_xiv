"""Tests for the analytics query."""

import sqlite3
from contextlib import closing

import pandas as pd

from crit_app_v2.db.analytics import ANALYTICS_COLUMNS, query_analysis_records


def _seed(database) -> None:
    """Insert analyses with an encounter, without one, and without a creation time."""
    with closing(sqlite3.connect(database)) as connection:
        for analysis_id, report_id in (("with", "r1"), ("without", "r2"), ("undated", "r3")):
            connection.execute(
                "INSERT INTO report VALUES (?, ?, 1, 0, 'Fight', 100.0, 'WhiteMage', 1,"
                " 1, 1, 'Mind', NULL, NULL, NULL, 1, 1, 1, 1, 1, 3.0, -1, 0.0,"
                " NULL, NULL, NULL, NULL, 0, 0)",
                (analysis_id, report_id),
            )
        connection.execute(
            "INSERT INTO encounter VALUES ('r1', 1, 97, NULL, 'Fight', 100.0, 'P',"
            " 'Cerberus', 1, NULL, NULL, 'WhiteMage', 'Healer')"
        )
        connection.executemany(
            "INSERT INTO creation_player_analysis VALUES (?, ?)",
            [
                ("with", "2025-01-08 10:00:00"),
                ("without", "2025-01-12T10:00:00.123456"),
                ("undated", None),
            ],
        )
        connection.commit()


def test_query_returns_dated_analyses_with_optional_encounter(app_database):
    """Mixed SQLite and ISO timestamps parse; undated rows are excluded."""
    _seed(app_database)

    df = query_analysis_records().set_index("analysis_id")

    assert list(df.columns) == [c for c in ANALYTICS_COLUMNS if c != "analysis_id"]
    assert set(df.index) == {"with", "without"}
    assert df.loc["with", ["encounter_id", "role", "job", "region"]].tolist() == [
        97,
        "Healer",
        "WhiteMage",
        "Cerberus",
    ]
    assert pd.isna(df.loc["without", "encounter_id"])
    assert df.loc["with", "creation_ts"] == pd.Timestamp("2025-01-08 10:00:00")
    assert df.loc["without", "creation_ts"] == pd.Timestamp("2025-01-12 10:00:00.123456")


def test_week_starts_on_monday(app_database):
    """Analyses are bucketed into the week beginning on the preceding Monday."""
    _seed(app_database)

    df = query_analysis_records().set_index("analysis_id")

    assert df.loc["with", "week_start"] == pd.Timestamp("2025-01-06")
    assert df.loc["without", "week_start"] == pd.Timestamp("2025-01-06")


def test_empty_database_gives_empty_frame(app_database):
    """No analyses yield an empty frame with the expected columns."""
    df = query_analysis_records()

    assert df.empty
    assert list(df.columns) == ANALYTICS_COLUMNS


def test_same_named_encounter_players_do_not_duplicate_analytics(app_database):
    """Join the saved player ID even when two actors share a name."""
    _seed(app_database)
    with closing(sqlite3.connect(app_database)) as db, db:
        db.execute(
            "INSERT INTO encounter VALUES ('r1', 1, 97, NULL, 'Fight', 100.0, 'P',"
            " 'Jenova', 2, NULL, NULL, 'BlackMage', 'Magical Ranged')"
        )
    rows = query_analysis_records().query("analysis_id == 'with'")
    assert len(rows) == 1
    assert rows.iloc[0]["job"] == "WhiteMage"
