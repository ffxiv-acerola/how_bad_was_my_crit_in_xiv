"""Read-only analytics queries over saved player analyses."""

from pathlib import Path

import pandas as pd

from crit_app_v2.db.connection import get_connection

ANALYTICS_COLUMNS = [
    "analysis_id",
    "creation_ts",
    "week_start",
    "encounter_id",
    "role",
    "job",
    "region",
]


def query_analysis_records(database_uri: Path | None = None) -> pd.DataFrame:
    """Load one row per created player analysis.

    Parameters
    ----------
    database_uri
        Database path override. Defaults to the configured application database.

    Returns
    -------
    pandas.DataFrame
        Columns ``ANALYTICS_COLUMNS``. ``creation_ts`` and ``week_start`` are
        datetimes, with ``week_start`` the Monday of the creation week. The
        encounter columns are null when no encounter was saved for the analysis.
    """
    with get_connection(database_uri) as connection:
        df = pd.read_sql_query(
            """
            SELECT
                cpa.analysis_id AS analysis_id,
                cpa.creation_ts AS creation_ts,
                DATE(
                    cpa.creation_ts,
                    '-' || ((CAST(strftime('%w', cpa.creation_ts) AS INTEGER) + 6) % 7)
                        || ' days'
                ) AS week_start,
                e.encounter_id AS encounter_id,
                e.role AS role,
                e.job AS job,
                e.player_server AS region
            FROM creation_player_analysis cpa
            LEFT JOIN report r USING (analysis_id)
            LEFT JOIN encounter e USING (report_id, fight_id, player_name)
            WHERE cpa.creation_ts IS NOT NULL
            """,
            connection,
        )
    df["week_start"] = pd.to_datetime(df["week_start"])
    # Legacy SQLite datetime adapters use a space; newer writers use ISO's T.
    df["creation_ts"] = pd.to_datetime(df["creation_ts"], format="mixed")
    return pd.DataFrame(df[ANALYTICS_COLUMNS])
