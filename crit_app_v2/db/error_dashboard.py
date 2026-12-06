"""Read and synchronize analysis errors for the private dashboard."""

import sqlite3
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict

from crit_app_v2.db.connection import get_connection


class ErrorScope(StrEnum):
    """Source table for an analysis error."""

    PLAYER = "Player"
    PARTY = "Party"


class DashboardError(BaseModel):
    """An error row normalized across player and party analyses."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    error_id: str
    scope: ErrorScope
    report_id: str
    fight_id: int
    encounter_id: int
    encounter_name: str | None
    phase: int
    player_name: str
    job: str
    main_stat: int
    secondary_stat: int | None
    determination: int
    speed: int
    critical_hit: int
    direct_hit: int
    weapon_damage: int
    error_message: str
    traceback: str
    error_ts: str
    error_week: str | None
    error_active: bool


class StatusChange(BaseModel):
    """A requested status update against the displayed database version."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="forbid", strict=True
    )

    error_id: str
    scope: ErrorScope
    error_ts: str
    original_active: bool
    active: bool


class ErrorSyncConflict(Exception):
    """An error was changed or removed since the dashboard loaded it."""


_TABLES = {
    ErrorScope.PLAYER: "error_player_analysis",
    ErrorScope.PARTY: "error_party_analysis",
}

_QUERY = """
SELECT *, DATE(error_ts,
    '-' || ((CAST(strftime('%w', error_ts) AS INTEGER) + 6) % 7) || ' days'
) AS error_week
FROM (
    SELECT error_id, 'Player' AS scope, report_id, fight_id, encounter_id,
        encounter_name, phase_id AS phase, player_name, job,
        main_stat_pre_bonus AS main_stat, secondary_stat, determination, speed,
        critical_hit, direct_hit, weapon_damage, error_message, traceback,
        error_ts, error_active
    FROM error_player_analysis
    UNION ALL
    SELECT error_id, 'Party' AS scope, report_id, fight_id, encounter_id,
        NULL AS encounter_name, fight_phase AS phase, player_name, job,
        main_stat_no_buff AS main_stat, secondary_stat_no_buff AS secondary_stat,
        determination, speed, critical_hit, direct_hit, weapon_damage,
        error_message, traceback, error_ts, error_active
    FROM error_party_analysis
)
ORDER BY error_ts DESC, scope, error_id
"""


def synchronize_errors(changes: list[StatusChange]) -> list[DashboardError]:
    """Atomically save edited statuses and return the latest error rows.

    Raises
    ------
    ErrorSyncConflict
        A changed row no longer matches the version displayed to the user.
    """
    with get_connection() as connection:
        # Acquire a write lock even for a refresh so the returned snapshot and
        # the applied changes belong to the same transaction.
        _ = connection.execute("BEGIN IMMEDIATE")
        for change in changes:
            table = _TABLES[change.scope]
            cursor = connection.execute(
                f"UPDATE {table} SET error_active = ? "
                "WHERE error_id = ? AND error_ts = ? AND error_active = ?",
                (
                    change.active,
                    change.error_id,
                    change.error_ts,
                    change.original_active,
                ),
            )
            if cursor.rowcount != 1:
                raise ErrorSyncConflict(
                    f"{change.scope} error {change.error_id} changed since loading."
                )
        connection.row_factory = sqlite3.Row
        return [
            DashboardError.model_validate(dict(row))
            for row in connection.execute(_QUERY)
        ]
