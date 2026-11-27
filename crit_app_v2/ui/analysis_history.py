"""Presentation helpers for the analysis-history grid."""

from typing import Any

from crit_app_v2.analysis_history import AnalysisScope, HistoryLibrary, HistoryRecord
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
    {"field": "player", "headerName": "Player", "flex": 1, "minWidth": 150},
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
    """Convert a player-analysis record to a grid row."""
    return {
        "link": f"[Player analysis](/analysis/{record.analysis_id})",
        "logDate": record.log_datetime.strftime("%Y-%m-%d"),
        "fight": record.encounter_short_name,
        "killTime": format_kill_time(record.kill_time),
        "job": record.job,
        "player": record.player_name,
        "percentile": record.percentile,
        "analysisDate": record.analysis_datetime.strftime("%Y-%m-%d %H:%M"),
    }


def history_rows(library: HistoryLibrary) -> list[dict[str, Any]]:
    """Return grid rows for the library, newest first.

    Party analyses are omitted until the party-analysis page exists in the
    application.
    """
    return [
        history_row(record)
        for record in library.newest_first()
        if record.scope is AnalysisScope.PLAYER
    ]
