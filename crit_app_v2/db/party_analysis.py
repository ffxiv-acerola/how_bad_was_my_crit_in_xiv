"""Database queries and updates for party analyses."""

from collections.abc import Sequence
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from crit_app_v2.db.connection import get_connection


class PartyReportRecord(BaseModel):
    """A saved party identity and its linked player analyses."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    party_analysis_id: str
    report_id: str
    fight_id: int
    phase_id: int
    redo_analysis_flag: bool
    player_analysis_ids: tuple[str, ...] = Field(min_length=4, max_length=8)

    @field_validator("player_analysis_ids")
    @classmethod
    def validate_members(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Require unambiguous saved player IDs.

        Parameters
        ----------
        value
            Linked player analysis IDs.

        Returns
        -------
        tuple[str, ...]
            Unique linked IDs in the original order.

        Raises
        ------
        ValueError
            If a player analysis ID appears more than once.
        """
        if len(set(value)) != len(value):
            raise ValueError("Party report has duplicate player analyses.")
        return value


def load_party_report(analysis_id: str) -> PartyReportRecord | None:
    """Read a saved party record and its ordered player IDs.

    Parameters
    ----------
    analysis_id
        Canonical party analysis ID.

    Returns
    -------
    PartyReportRecord or None
        Saved party identity, redo flag and linked players, or None if unknown.
    """
    with get_connection() as con:
        row = con.execute(
            """SELECT party_analysis_id, report_id, fight_id, phase_id, redo_analysis_flag,
                      analysis_id_1, analysis_id_2, analysis_id_3, analysis_id_4,
                      analysis_id_5, analysis_id_6, analysis_id_7, analysis_id_8
               FROM party_report WHERE party_analysis_id = ?""",
            (analysis_id,),
        ).fetchone()
    if row is None:
        return None
    party_id, report_id, fight_id, phase_id, redo, *members = row
    return PartyReportRecord(
        party_analysis_id=party_id,
        report_id=report_id,
        fight_id=fight_id,
        phase_id=phase_id,
        redo_analysis_flag=redo,
        player_analysis_ids=tuple(member for member in members if member is not None),
    )


def save_party_report(
    party_analysis_id: str,
    report_id: str,
    fight_id: int,
    phase_id: int,
    player_analysis_ids: Sequence[str],
) -> None:
    """Publish the complete roster of a successfully persisted party result.

    Parameters
    ----------
    party_analysis_id
        Canonical ID of the saved party result.
    report_id, fight_id
        FFLogs report and resolved fight identifiers.
    phase_id
        Selected phase, or zero for the entire fight.
    player_analysis_ids
        Four to eight unique saved player analysis IDs belonging to the party.

    Raises
    ------
    ValueError
        If the player analysis IDs are duplicated or the roster size is unsupported.
    sqlite3.Error
        If the party report row cannot be written.
    """
    if not 4 <= len(player_analysis_ids) <= 8 or len(set(player_analysis_ids)) != len(
        player_analysis_ids
    ):
        raise ValueError(
            "A party report requires four to eight unique player analyses."
        )
    members = tuple(player_analysis_ids) + (None,) * (8 - len(player_analysis_ids))
    update_party_report_table(
        (party_analysis_id, report_id, fight_id, phase_id, *members, 0)
    )


def flag_party_report_recompute(analysis_id: str) -> None:
    """Keep an existing party flagged until all replacement results are saved.

    Parameters
    ----------
    analysis_id
        ID of the saved party whose result is being replaced.

    Raises
    ------
    sqlite3.Error
        If the recomputation flag cannot be updated.
    """
    with get_connection() as con:
        _ = con.execute(
            "UPDATE party_report SET redo_analysis_flag = 1 WHERE party_analysis_id = ?",
            (analysis_id,),
        )


def check_valid_party_analysis_id(party_analysis_id: str | None) -> bool:
    """Check if a player analysis ID exists in the database.

    Args:
        party_analysis_id (str | None): Unique analysis identifier to check

    Returns:
        bool: True if analysis ID exists in database, False otherwise
    """
    if party_analysis_id is None:
        return False

    sql_query = """
    select
        count(1)
    from
        party_report
    where
        party_analysis_id = ?
    """
    params = (party_analysis_id,)

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)
        valid_party_analysis_id = cur.fetchone()[0]

    valid_party_analysis_id = False if valid_party_analysis_id == 0 else True
    return valid_party_analysis_id


def check_prior_party_analysis_via_player_analyses(
    player_analysis_ids: list[str],
) -> tuple[str | None, int]:
    """
    Find a party with exactly the supplied unique player analysis IDs.

    Membership is order-independent and nullable slots allow smaller parties.

    Args:
        player_analysis_ids (list[str]): Unique player analysis IDs.

    Returns:
        tuple[str | None, int]:
            A 2-tuple where the first element is the matching party_analysis_id or None,
            and the second element is the redo_analysis_flag (defaulting to 0 if not found).
    """
    if not player_analysis_ids or len(set(player_analysis_ids)) != len(
        player_analysis_ids
    ):
        return None, 0
    placeholders = ",".join("?" for _ in player_analysis_ids)
    sql_query = f"""
    SELECT
        party_analysis_id,
        redo_analysis_flag,
        analysis_id_1, analysis_id_2, analysis_id_3, analysis_id_4,
        analysis_id_5, analysis_id_6, analysis_id_7, analysis_id_8
    FROM
        party_report
    WHERE
        analysis_id_1 IN ({placeholders})
    ORDER BY party_analysis_id
    """

    params = player_analysis_ids

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)
        candidates = cur.fetchall()

    expected = sorted(player_analysis_ids)
    for analysis_id, redo, *members in candidates:
        if sorted(member for member in members if member is not None) == expected:
            return analysis_id, redo
    return None, 0


def get_party_analysis_encounter_info(
    party_analysis_id: str,
) -> tuple[str, int, int, int | None, int, str, float, int]:
    """Retrieve encounter information for a given party analysis ID.

    Args:
        party_analysis_id (str): Unique identifier for the party analysis

    Returns:
        tuple[str, int, int, int | None, int, str, float, int]
            Encounter information including:
            - report_id (str): FFLogs report identifier
            - fight_id (int): Fight ID within the report
            - phase_id (int): Phase ID within the fight
            - last_phase_index (int | None): Last phase reached in the encounter.
            - encounter_id (int): Encounter ID
            - encounter_name (str): Name of the encounter
            - kill_time (float): Time taken to complete the encounter
            - redo_analysis_flag (int): Party-analysis recompute flag.
    """
    sql_query = """
    select DISTINCT
        report_id,
        fight_id,
        phase_id,
        last_phase_index,
        encounter_id,
        encounter_name,
        kill_time,
        redo_analysis_flag
    from
        party_report pr
        inner join encounter e using (report_id, fight_id)
    where
        party_analysis_id = ?
    """
    params = (party_analysis_id,)

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)
        # FIXME: check if none, redirect 404
        (
            report_id,
            fight_id,
            phase_id,
            last_phase_index,
            encounter_id,
            encounter_name,
            kill_time,
            redo_analysis_flag,
        ) = cur.fetchone()

    return (
        report_id,
        fight_id,
        phase_id,
        last_phase_index,
        encounter_id,
        encounter_name,
        kill_time,
        redo_analysis_flag,
    )


def get_party_analysis_player_build(
    party_analysis_id: str,
) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """
    Retrieve player information for a given party analysis ID.

    This function queries the database to fetch detailed information about each player
    involved in a specific party analysis. It gathers data such as player jobs, names,
    analysis IDs, pet IDs, and other relevant statistics.

    Args:
        party_analysis_id (str): Unique identifier for the party analysis.

    Returns:
        tuple[list[dict[str, Any]], list[list[str]]]
            - etro_job_build_information (list[dict[str, Any]]):
                A list of dictionaries where each dictionary contains detailed analysis
                information for a player, including stats and identifiers.

            - player_analysis_selector_options (list[list[str]]):
                A list of lists, each containing the job, player name, and analysis ID
                for use in selection interfaces.
    """
    sql_query = """
    SELECT distinct
        r.analysis_id,
        e.role,
        r.job,
        e.player_name,
        e.player_id,
        r.main_stat_pre_bonus,
        r.secondary_stat_pre_bonus,
        r.determination,
        r.speed,
        r.critical_hit,
        r.direct_hit,
        r.weapon_damage,
        r.delay,
        r.job_build_id,
        r.job_build_provider
    FROM
        report r
        inner join encounter e using (report_id, fight_id, player_id)
    WHERE r.analysis_id IN (
        SELECT analysis_id_1 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_2 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_3 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_4 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_5 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_6 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_7 FROM party_report WHERE party_analysis_id = ?
        UNION ALL
        SELECT analysis_id_8 FROM party_report WHERE party_analysis_id = ?
    )
    order by r.job, e.player_name, e.player_id
    """
    params = tuple([party_analysis_id] * 8)

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)

        # Query
        columns = [col[0] for col in cur.description]
        rows = cur.fetchall()

        # transform into outputs used by site
        etro_job_build_information = [dict(zip(columns, r)) for r in rows]
        player_analysis_selector_options = [[r[2], r[3], r[0]] for r in rows]

    return (
        etro_job_build_information,
        player_analysis_selector_options,
    )


def update_party_report_table(db_row: Sequence[Any]) -> None:
    """
    Insert or replace a record in the party_report table.

    This function takes a tuple representing a row of data corresponding to the columns
    in the 'party_report' table. It inserts a new record or replaces an existing one
    based on the primary key constraints.

    Args:
        db_row (Sequence[Any]): Values for the columns in the ``party_report`` table.

    Returns:
        None
    """
    with get_connection() as con:
        cur = con.cursor()
        cur.execute(
            """
            insert
            or replace into party_report
            values
                (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            db_row,
        )


def unflag_party_report_recompute(analysis_id: str) -> None:
    """
    Set the recompute flag to 0 for a party analysis ID.

    Used after the report has been recomputed.

    Parameters:
        analysis_id (str): The ID of the party analysis to update.
    """
    with get_connection() as con:
        cur = con.cursor()

        cur.execute(
            """
        update party_report
        set
            redo_analysis_flag = 0
        where
            party_analysis_id = ?
        """,
            (analysis_id,),
        )
