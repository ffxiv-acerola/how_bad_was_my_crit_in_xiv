"""Presentation helpers for the analysis-history grid."""

from typing import Any
from urllib.parse import quote

from crit_app_v2.analysis_history import (
    AnalysisScope,
    Hierarchy,
    HistoryLibrary,
    HistoryRecord,
)
from crit_app_v2.analysis_history.party_records import PartyHistoryMember
from crit_app_v2.game_data import JOB_SPECS
from crit_app_v2.ui.fflogs_encounter import format_kill_time

HISTORY_GRID_ID = "history-grid"

COLUMN_DEFS: list[dict[str, Any]] = [
    {"field": "link", "headerName": "Link", "cellRenderer": "markdown", "width": 160},
    {"field": "logDate", "headerName": "Log date", "width": 130},
    {"field": "fight", "headerName": "Fight", "width": 130},
    {"field": "killTime", "headerName": "Kill time", "width": 130},
    {
        "field": "job",
        "headerName": "Job",
        "width": 90,
        "cellStyle": {
            "fontFamily": "job-icons",
            "fontSize": "1.4em",
            "textAlign": "center",
        },
    },
    {
        "field": "player",
        "headerName": "Player / Party",
        "flex": 1,
        "minWidth": 240,
        "cellRenderer": "HistoryPlayers",
        # The changing value refreshes the cell after a row transaction.
        # Sorting and filtering still use the original player or party label.
        "valueGetter": {
            "function": "params.data.expanded ? 'Hide ' + params.data.player : params.data.player"
        },
        "filterValueGetter": {"function": "params.data.player"},
        "comparator": {"function": "compareHistoryPlayers"},
        "autoHeight": True,
    },
    {
        "field": "percentile",
        "headerName": "Percentile",
        "width": 130,
        "type": "numericColumn",
        "filter": "agNumberColumnFilter",
        "valueFormatter": {"function": "d3.format('.0%')(params.value)"},
    },
    {
        "field": "analysisDate",
        "headerName": "Analysis date",
        "width": 180,
        "sort": "desc",
    },
]


def history_row(record: HistoryRecord) -> dict[str, Any]:
    """Convert a completed player or party analysis to a top-level grid row."""
    is_party = record.scope is AnalysisScope.PARTY
    analysis_id = quote(record.analysis_id, safe="")
    link = (
        f"[Party analysis](/party_analysis/{analysis_id})"
        if is_party
        else f"[Player analysis](/analysis/{analysis_id})"
    )
    player = record.player_name
    if is_party:
        player = f"{record.party_size} players" if record.party_size else "View players"
    return {
        "rowId": f"{'party' if is_party else 'player'}:{record.analysis_id}",
        "party": is_party,
        "link": link,
        "logDate": record.log_datetime.strftime("%Y-%m-%d"),
        "fight": record.encounter_short_name,
        "killTime": format_kill_time(record.kill_time),
        "job": record.job,
        "player": player,
        "percentile": record.percentile,
        "analysisDate": record.analysis_datetime.strftime("%Y-%m-%d %H:%M"),
    }


def history_rows(library: HistoryLibrary) -> list[dict[str, Any]]:
    """Return top-level analyses newest first, omitting legacy child records."""
    return [
        history_row(record)
        for record in library.newest_first()
        if record.hierarchy is not Hierarchy.CHILD
    ]


def party_member_rows(members: tuple[PartyHistoryMember, ...]) -> list[dict[str, Any]]:
    """Convert trusted linked players to the compact roster shown within a party row."""
    return [
        {
            "id": member.analysis_id,
            "href": f"/analysis/{quote(member.analysis_id, safe='')}",
            "player": member.player_name,
            "job": JOB_SPECS[member.job].icon_glyph,
            "jobName": JOB_SPECS[member.job].display_name,
            "percentile": member.percentile,
        }
        for member in members
    ]
