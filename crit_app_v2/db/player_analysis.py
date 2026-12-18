"""Database queries and updates for player analyses."""

import datetime
import json
import logging
import sqlite3
from contextlib import nullcontext
from typing import Any, ClassVar, NamedTuple, cast

from pydantic import BaseModel, ConfigDict

from crit_app_v2.db.connection import get_connection
from crit_app_v2.game_data import JOB_SPECS, Role
from crit_app_v2.player_analysis.preparation.models import PreparedPlayerAnalysis

logger = logging.getLogger(__name__)


class PlayerBuildReference(NamedTuple):
    """Build provenance in the order used by the player lookup."""

    provider: str | None = None
    url: str | None = None
    build_id: str | None = None
    selected_index: int | None = None


class PlayerAnalysisRecord(BaseModel):
    """Validated report-table data for a completed player analysis."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    analysis_id: str
    report_id: str
    fight_id: int
    phase_id: int
    encounter_name: str
    active_dps_time: float
    job: str
    player_id: int
    main_stat_pre_bonus: int
    main_stat: int
    main_stat_type: str
    secondary_stat_pre_bonus: int | None
    secondary_stat: int | None
    secondary_stat_type: str | None
    determination: int
    speed: int
    critical_hit: int
    direct_hit: int
    weapon_damage: int
    delay: float
    medication_amount: int
    party_bonus: float
    job_build_id: str | None = None
    job_build_provider: str | None = None
    job_build_url: str | None = None
    job_build_index: int | None = None
    redo_dps_pdf_flag: int = 0
    redo_rotation_flag: int = 0

    @classmethod
    def from_prepared(
        cls,
        prepared: PreparedPlayerAnalysis,
        analysis_id: str,
        encounter_name: str,
        active_dps_time: float,
        build_reference: PlayerBuildReference,
    ) -> "PlayerAnalysisRecord":
        """Map validated inputs and rotation metadata to a report record."""
        player = prepared.player_input.player
        stats = prepared.player_input.stats
        return cls(
            analysis_id=analysis_id,
            report_id=prepared.encounter.encounter_url.report_id,
            fight_id=prepared.encounter.fight_id_resolved,
            phase_id=prepared.phase_id,
            encounter_name=encounter_name,
            active_dps_time=active_dps_time,
            job=JOB_SPECS[player.job].fflogs_name,
            player_id=player.player_id,
            main_stat_pre_bonus=stats.main_stat_pre_bonus,
            main_stat=stats.main_stat,
            main_stat_type=stats.main_stat_type,
            secondary_stat_pre_bonus=stats.secondary_stat_pre_bonus,
            secondary_stat=stats.secondary_stat,
            secondary_stat_type=stats.secondary_stat_type,
            determination=stats.determination,
            speed=stats.speed_stat,
            critical_hit=stats.critical_hit,
            direct_hit=stats.direct_hit,
            weapon_damage=stats.weapon_damage,
            delay=stats.delay,
            medication_amount=-1,
            party_bonus=stats.party_bonus,
            job_build_provider=build_reference.provider,
            job_build_url=build_reference.url,
            job_build_id=build_reference.build_id,
            job_build_index=build_reference.selected_index,
        )

    def to_row(self) -> tuple[object, ...]:
        """Map the validated record to the legacy report table column order."""
        return tuple(self.model_dump().values())


class PlayerAnalysisCreationRecord(BaseModel):
    """Validated creation timestamp for a completed player analysis."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    analysis_id: str
    creation_ts: datetime.datetime

    def to_row(self) -> tuple[str, str]:
        """Map the creation record to its database column order."""
        return self.analysis_id, self.creation_ts.isoformat()


def load_player_analysis_record(analysis_id: str) -> PlayerAnalysisRecord | None:
    """Read and validate the report row without joining an ambiguous roster.

    Returns ``None`` if the analysis ID does not exist.
    """
    columns = tuple(PlayerAnalysisRecord.model_fields)
    with get_connection() as connection:
        cursor = connection.execute(
            f"SELECT {', '.join(columns)} FROM report WHERE analysis_id = ?",
            (analysis_id,),
        )
        row = cast(tuple[object, ...] | None, cursor.fetchone())
    return (
        PlayerAnalysisRecord.model_validate(dict(zip(columns, row, strict=True)))
        if row
        else None
    )


def player_analysis_meta_info(analysis_id: str) -> tuple[str, str, str, float] | None:
    """Get metadata information for a player analysis.

    Args:
        analysis_id (str): Unique analysis identifier

    Returns:
        tuple[str, str, str, float] | None
            Metadata values in player name, job, encounter name, and kill time
            order. Returns None if the analysis is not found.
    """
    sql_query = """
        select distinct
        encounter.player_name as player_name,
        report.job as job,
        report.encounter_name as encounter_name,
        kill_time
    from
        report
        inner join encounter using (report_id, fight_id, player_id)
    where
        analysis_id = ?
    """
    params = (analysis_id,)

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)

        meta_info = cur.fetchone()

    return meta_info


def update_player_analysis_creation_table(record: PlayerAnalysisCreationRecord) -> None:
    """Insert or replace a validated creation timestamp."""
    with get_connection() as con:
        _write_creation(con, record)


def _write_creation(
    con: sqlite3.Connection, record: PlayerAnalysisCreationRecord
) -> None:
    """Write a creation timestamp on an existing connection."""
    _ = con.execute(
        """
        insert or replace into creation_player_analysis (analysis_id, creation_ts)
        values (?, ?)
        """,
        record.to_row(),
    )


def search_prior_player_analyses(
    report_id: str,
    fight_id: int,
    fight_phase: int,
    job: str,
    player_id: int,
    main_stat_pre_bonus: int,
    secondary_stat_pre_bonus: int | None,
    determination: int,
    speed: int,
    critical_hit: int,
    direct_hit: int,
    weapon_damage: int,
    delay: float,
    party_bonus: float,
    job_build_provider: str | None = None,
    job_build_url: str | None = None,
    job_build_id: str | None = None,
    job_build_index: int | None = None,
    *,
    _connection: sqlite3.Connection | None = None,
) -> tuple[str | None, bool]:
    """Search for matching prior player analyses in database.

    Args:
        report_id (str): FFLogs report identifier
        fight_id (int): Fight ID within report
        fight_phase (int): Phase ID within fight
        job (str): Player job/class
        player_id (int): FFLogs actor ID within the report.
        main_stat_pre_bonus (int): Main stat value, without bonus applied
        secondary_stat_pre_bonus (int | None): Secondary stat value, without bonus applied
        determination (int): Determination stat
        speed (int): Speed/SkS/SpS stat
        critical_hit (int): Critical hit stat
        direct_hit (int): Direct hit stat
        weapon_damage (int): Weapon damage
        delay (float): Weapon delay
        job_build_provider, job_build_url, job_build_id, job_build_index:
            Retained for caller compatibility; provenance does not determine
            whether the calculation is identical.
        party_bonus (float): Party bonus used in the calculation.
        _connection (sqlite3.Connection | None): Existing transaction, if any.

    Returns:
        tuple[str | None, bool]
            Matching analysis ID and whether its redo flags are set. When no
            matching analysis exists, returns ``(None, False)``.
    """
    tank_jobs = tuple(
        spec.fflogs_name for spec in JOB_SPECS.values() if spec.role is Role.TANK
    )
    tank_placeholders = ", ".join("?" for _ in tank_jobs)
    sql_query = f"""
    SELECT
        analysis_id,
        redo_rotation_flag,
        redo_dps_pdf_flag
    FROM
        report
    WHERE
        report_id = ?
        AND fight_id = ?
        AND phase_id = ?
        AND job = ?
        AND player_id = ?
        AND main_stat_pre_bonus = ?
        AND (
            secondary_stat_pre_bonus = ?
            OR job NOT IN ({tank_placeholders})
        )
        AND determination = ?
        AND speed = ?
        AND critical_hit = ?
        AND direct_hit = ?
        AND weapon_damage = ?
        AND delay = ?
        AND party_bonus = ?
    ORDER BY analysis_id
    LIMIT 2
    """

    params = (
        report_id,
        fight_id,
        fight_phase,
        job,
        player_id,
        main_stat_pre_bonus,
        secondary_stat_pre_bonus,
        *tank_jobs,
        determination,
        speed,
        critical_hit,
        direct_hit,
        weapon_damage,
        delay,
        party_bonus,
    )

    with (
        nullcontext(_connection) if _connection is not None else get_connection() as con
    ):
        cur = con.cursor()
        _ = cur.execute(sql_query, params)
        prior_analyses = cast(list[tuple[str, int, int]], cur.fetchall())

    if not prior_analyses:
        return None, False
    if len(prior_analyses) > 1:
        logger.warning(
            "Duplicate player analyses found; reusing %s", prior_analyses[0][0]
        )
    existing_analysis_id = prior_analyses[0][0]
    redo_flags = (prior_analyses[0][1] == 1) or (prior_analyses[0][2] == 1)

    return existing_analysis_id, redo_flags


def save_player_analysis_if_new(
    record: PlayerAnalysisRecord, creation: PlayerAnalysisCreationRecord
) -> str:
    """Atomically reuse a matching analysis or publish a completed new one.

    The caller must save the new analysis blobs before calling this function.
    Returns the existing or newly inserted analysis ID. Concurrent saves may
    leave unreferenced blobs for the caller's unused ID.

    Parameters
    ----------
    record
        Completed player-analysis record.
    creation
        Creation timestamp for the same analysis ID.

    Returns
    -------
    str
        ID of the matching prior analysis or the newly saved analysis.

    Raises
    ------
    ValueError
        If the report and creation records refer to different analyses.
    sqlite3.Error
        If the transaction or either database write fails.
    """
    if record.analysis_id != creation.analysis_id:
        raise ValueError("Report and creation records must have the same analysis ID.")

    with get_connection() as con:
        _ = con.execute("BEGIN IMMEDIATE")
        existing_id, _ = search_prior_player_analyses(
            record.report_id,
            record.fight_id,
            record.phase_id,
            record.job,
            record.player_id,
            record.main_stat_pre_bonus,
            record.secondary_stat_pre_bonus,
            record.determination,
            record.speed,
            record.critical_hit,
            record.direct_hit,
            record.weapon_damage,
            record.delay,
            record.party_bonus,
            record.job_build_provider,
            record.job_build_url,
            record.job_build_id,
            record.job_build_index,
            _connection=con,
        )
        if existing_id is not None:
            return existing_id
        _write_report(con, record, replace=False)
        _write_creation(con, creation)
    return record.analysis_id


def check_valid_player_analysis_id(analysis_id: str | None) -> bool:
    """Check if a player analysis ID exists in the database.

    Args:
        analysis_id (str | None): Unique analysis identifier to check

    Returns:
        bool: True if analysis ID exists in database, False otherwise
    """
    if analysis_id is None:
        return False

    sql_query = """
    select
        count(analysis_id)
    from
        report
    where
        analysis_id = ?
    """
    params = (analysis_id,)

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)
        valid_analysis_id = cur.fetchall()[0][0]

    valid_analysis_id = False if valid_analysis_id == 0 else True
    return valid_analysis_id


def retrieve_player_analysis_information(analysis_id: str) -> dict[str, Any] | None:
    """Retrieve player analysis information from database.

    Args:
        analysis_id (str): Unique analysis identifier

    Returns:
        dict[str, Any] | None
            Analysis information keyed by column name, or None if no record exists.
    """
    sql_query = """
    select
        report_id,
        fight_id,
        encounter.encounter_name as encounter_name,
        encounter.player_name as player_name,
        encounter.job as job,
        player_id,
        pet_ids,
        excluded_enemy_ids,
        role,
        encounter_id,
        kill_time,
        phase_id,
        last_phase_index,
        main_stat,
        main_stat_pre_bonus,
        secondary_stat,
        secondary_stat_pre_bonus,
        determination,
        speed,
        critical_hit,
        direct_hit,
        weapon_damage,
        delay,
        party_bonus,
        medication_amount,
        job_build_id,
        job_build_provider,
        redo_rotation_flag,
        redo_dps_pdf_flag
    from
        encounter
        inner join report using (report_id, fight_id, player_id)
    where
        analysis_id = ?
    """
    params = (analysis_id,)

    with get_connection() as con:
        cur = con.cursor()
        cur.execute(sql_query, params)

        columns = [col[0] for col in cur.description]
        row = cur.fetchone()
        result = dict(zip(columns, row)) if row else None

    if result is None:
        return None

    if result["pet_ids"] is not None:
        result["pet_ids"] = json.loads(result["pet_ids"])

    if result["excluded_enemy_ids"] is not None:
        result["excluded_enemy_ids"] = json.loads(result["excluded_enemy_ids"])

    return result


def update_report_table(record: PlayerAnalysisRecord) -> None:
    """Insert a validated player analysis into the report table."""
    with get_connection() as con:
        _write_report(con, record, replace=True)


def _write_report(
    con: sqlite3.Connection, record: PlayerAnalysisRecord, *, replace: bool
) -> None:
    """Write a report record on an existing connection."""
    columns = tuple(type(record).model_fields)
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(columns)
    insert = "INSERT OR REPLACE" if replace else "INSERT"
    _ = con.execute(
        f"{insert} INTO report ({column_sql}) VALUES ({placeholders})",
        record.to_row(),
    )


def unflag_report_recompute(analysis_id: str) -> None:
    """
    Set the recompute flag to 0 for a given analysis ID.

    Parameters:
    analysis_id (str): The ID of the analysis to update.
    """
    with get_connection() as con:
        cur = con.cursor()

        cur.execute(
            """
        update report
        set
            redo_dps_pdf_flag = 0
        where
            analysis_id = ?
        """,
            (analysis_id,),
        )


def flag_player_recompute(analysis_id: str) -> None:
    """Keep both blobs marked stale until a complete replacement is published.

    Parameters
    ----------
    analysis_id
        ID of the existing player analysis being rebuilt.

    Raises
    ------
    sqlite3.Error
        If the rotation and distribution recomputation flags cannot be updated.
    """
    with get_connection() as con:
        _ = con.execute(
            "UPDATE report SET redo_rotation_flag = 1, redo_dps_pdf_flag = 1 WHERE analysis_id = ?",
            (analysis_id,),
        )


def unflag_redo_rotation(analysis_id: str) -> None:
    """
    Set the redo rotation flag to 0 for a given analysis ID.

    Parameters:
        analysis_id (str): The ID of the analysis to update.
    """
    with get_connection() as con:
        cur = con.cursor()

        cur.execute(
            """
        update report
        set
            redo_rotation_flag = 0
        where
            analysis_id = ?
        """,
            (analysis_id,),
        )
