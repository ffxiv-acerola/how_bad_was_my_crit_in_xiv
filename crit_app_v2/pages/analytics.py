"""Page showing usage statistics for saved analyses."""

from typing import Any

import dash
import dash_mantine_components as dmc
import pandas as pd
import plotly.express as px
from dash import Input, Output, callback, dcc
from dash.exceptions import PreventUpdate
from plotly.graph_objects import Figure

from crit_app_v2.analytics import (
    available_patches,
    encounter_counts,
    enrich_analysis_records,
    region_counts,
    role_job_counts,
    weekly_counts,
)
from crit_app_v2.db.analytics import query_analysis_records

dash.register_page(__name__, path="/analytics")

ALL_PATCHES = "All"
PATCH_SELECT_ID = "patch-selector"


def _load_records() -> pd.DataFrame:
    """Load and enrich every saved analysis."""
    return enrich_analysis_records(query_analysis_records())


def _patch_filter(selected: str | None) -> str | None:
    """Translate the select value to a patch filter (``None`` for all)."""
    return None if selected in (None, ALL_PATCHES) else selected


def _counts_table(df: pd.DataFrame) -> dmc.Table:
    """Render a count frame as a Mantine table."""
    return dmc.Table(
        data={
            "head": list(df.columns),
            "body": [list(row) for row in df.itertuples(index=False)],
        },
        striped=True,
        highlightOnHover=True,
        withTableBorder=True,
    )


def _bar(df: pd.DataFrame, **kwargs: Any) -> Figure:
    """Build a dark-themed bar chart."""
    return px.bar(df, template="plotly_dark", **kwargs)


def _role_job_figure(df: pd.DataFrame) -> Figure:
    """Stacked bar chart of analyses by role and job."""
    return _bar(
        df,
        x="Role",
        y="Analysis Count",
        color="job",
        text="job",
        barmode="stack",
        title="Role-Job Counts",
    ).update_layout(showlegend=False)


def layout() -> dmc.Container:
    """Render the analytics page, defaulting to the latest patch."""
    patches = available_patches()
    default_patch = patches[-1] if patches else ALL_PATCHES
    records = _load_records()
    weekly = _bar(
        weekly_counts(records),
        x="Date",
        y="Analysis Count",
        title=f"Weekly Analysis Counts, N = {len(records)}",
    )
    return dmc.Container(
        dmc.Stack(
            [
                dmc.Title("Analytics", order=2),
                dmc.Grid(
                    [
                        dmc.GridCol(
                            dcc.Graph(figure=weekly), span={"base": 12, "md": 8}
                        ),
                        dmc.GridCol(
                            dmc.Stack(
                                [
                                    dmc.Select(
                                        id=PATCH_SELECT_ID,
                                        label="Patch filter",
                                        data=[ALL_PATCHES, *patches],
                                        value=default_patch,
                                        allowDeselect=False,
                                    ),
                                    dmc.Box(id="encounter-table"),
                                ]
                            ),
                            span={"base": 12, "md": 4},
                        ),
                    ]
                ),
                dmc.Grid(
                    [
                        dmc.GridCol(
                            dcc.Graph(id="role-job-graph"), span={"base": 12, "md": 8}
                        ),
                        dmc.GridCol(
                            dcc.Graph(id="region-graph"), span={"base": 12, "md": 4}
                        ),
                    ]
                ),
            ],
            gap="lg",
        ),
        size="xl",
        py="xl",
    )


@callback(
    Output("encounter-table", "children"),
    Output("region-graph", "figure"),
    Output("role-job-graph", "figure"),
    Input(PATCH_SELECT_ID, "value"),
)
def update_charts(selected_patch: str | None) -> tuple[dmc.Table, Figure, Figure]:
    """Recompute the tables and charts for the selected patch."""
    if selected_patch is None:
        raise PreventUpdate
    if selected_patch != ALL_PATCHES and selected_patch not in available_patches():
        raise PreventUpdate
    patch = _patch_filter(selected_patch)
    records = _load_records()
    return (
        _counts_table(encounter_counts(records, patch)),
        _bar(
            region_counts(records, patch),
            x="Region",
            y="Analysis Count",
            title="Region Counts",
        ),
        _role_job_figure(role_job_counts(records, patch)),
    )
