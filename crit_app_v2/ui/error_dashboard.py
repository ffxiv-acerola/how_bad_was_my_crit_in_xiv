"""Presentation helpers for the private analysis-error dashboard."""

from collections import Counter
from urllib.parse import quote

import plotly.graph_objects as go

from crit_app_v2.db.error_dashboard import DashboardError
from crit_app_v2.game_data.encounters.specs import ENCOUNTER_SPECS
from crit_app_v2.game_data.jobs import JOB_SPECS, Job

COLUMN_DEFS: list[dict[str, object]] = [
    {"field": "resolved", "headerName": "Resolved", "editable": True, "width": 120},
    {"field": "error_id", "headerName": "ID", "width": 230},
    {"field": "error_ts", "headerName": "Date", "width": 180},
    {
        "field": "report",
        "headerName": "Report",
        "cellRenderer": "markdown",
        "width": 135,
    },
    {"field": "encounter", "headerName": "Encounter", "width": 170},
    {"field": "phase", "headerName": "Phase", "width": 90},
    {"field": "player_name", "headerName": "Player", "width": 160},
    {"field": "job", "headerName": "Job", "width": 100},
    {"field": "main_stat", "headerName": "Main Stat", "width": 120},
    {"field": "secondary_stat", "headerName": "SEC", "width": 100},
    {"field": "determination", "headerName": "DET", "width": 100},
    {"field": "speed", "headerName": "SPD", "width": 100},
    {"field": "critical_hit", "headerName": "CRT", "width": 100},
    {"field": "direct_hit", "headerName": "DHR", "width": 100},
    {"field": "weapon_damage", "headerName": "WD", "width": 100},
    {"field": "scope", "headerName": "Scope", "width": 110},
    {
        "field": "error_message",
        "headerName": "Error",
        "width": 300,
        "cellStyle": {"fontFamily": "monospace", "cursor": "pointer"},
    },
    {
        "field": "traceback",
        "headerName": "Traceback",
        "width": 500,
        "cellStyle": {"fontFamily": "monospace", "cursor": "pointer"},
    },
]


def error_rows(errors: list[DashboardError]) -> list[dict[str, object]]:
    """Convert error records into editable grid rows."""
    rows: list[dict[str, object]] = []
    for error in errors:
        encounter = ENCOUNTER_SPECS.get(error.encounter_id)
        try:
            job = JOB_SPECS[Job(error.job)].etro_name
        except ValueError:
            job = error.job
        row: dict[str, object] = error.model_dump(mode="json")
        row.update(
            resolved=not error.error_active,
            report=(
                f"[View FFLogs](https://www.fflogs.com/reports/"
                f"{quote(error.report_id, safe='')}?fight={error.fight_id}&type=damage-done)"
            ),
            encounter=encounter.name
            if encounter
            else error.encounter_name or str(error.encounter_id),
            job=job,
        )
        rows.append(row)
    return rows


def error_chart(errors: list[DashboardError]) -> go.Figure:
    """Plot weekly outstanding and resolved error counts as stacked bars."""
    counts = Counter(
        (error.error_week, error.error_active)
        for error in errors
        if error.error_week is not None
    )
    weeks = sorted({week for week, _ in counts})
    figure = go.Figure(
        [
            go.Bar(
                name="Outstanding",
                x=weeks,
                y=[counts[(week, True)] for week in weeks],
                marker_color="#fa5252",
            ),
            go.Bar(
                name="Resolved",
                x=weeks,
                y=[counts[(week, False)] for week in weeks],
                marker_color="#4dabf7",
            ),
        ]
    )
    figure.update_layout(
        title="Weekly Error Counts",
        xaxis_title="Week",
        yaxis_title="Count",
        template="plotly_dark",
        barmode="stack",
    )
    figure.update_xaxes(type="category")
    figure.update_yaxes(dtick=1)
    return figure
