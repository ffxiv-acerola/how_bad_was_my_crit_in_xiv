"""Page listing the analyses previously run in this browser."""

import logging

import dash
import dash_ag_grid as dag
import dash_mantine_components as dmc
from dash import Input, Output, State, callback, dcc
from dash.exceptions import PreventUpdate

from crit_app.analysis_history import (
    HistoryLibrary,
    history_from_storage,
    read_legacy_history,
)
from crit_app.analysis_history.party_records import load_party_history_members
from crit_app.ui.analysis_history import (
    COLUMN_DEFS,
    HISTORY_GRID_ID,
    history_rows,
    party_member_rows,
)

dash.register_page(__name__, path="/analysis_history")
logger = logging.getLogger(__name__)
HISTORY_PARTY_EVENT_ID = "history-party-event"


def layout() -> dmc.Container:
    """Render the history grid; rows are filled from the browser stores."""
    return dmc.Container(
        dmc.Stack(
            [
                dcc.Store(id=HISTORY_PARTY_EVENT_ID),
                dmc.Title("Analysis History", order=2),
                dmc.Text(
                    "This page keeps track of your previous analyses. Sort or "
                    "filter by any column, expand a party to see its players, "
                    "or follow a link to revisit an analysis.",
                    c="dimmed",
                ),
                dmc.Text(id="legacy-history-warning", c="yellow", size="sm"),
                dag.AgGrid(
                    id=HISTORY_GRID_ID,
                    rowData=[],
                    getRowId="params.data.rowId",
                    columnDefs=COLUMN_DEFS,
                    defaultColDef={"sortable": True, "filter": True, "resizable": True},
                    dashGridOptions={
                        "theme": {"function": "mantineQuartz(themeQuartz, agGrid)"},
                        "pagination": True,
                        "paginationPageSize": 25,
                        "paginationPageSizeSelector": [25, 50, 100],
                        "domLayout": "autoHeight",
                        "suppressCellFocus": True,
                        "localeText": {"noRowsToShow": "No analyses yet."},
                        "rowClassRules": {"history-party-row": "params.data.party"},
                    },
                    style={"height": None},
                ),
            ],
            gap="md",
        ),
        size="xl",
        py="xl",
    )


def merged_history(history_data: object, legacy_history_data: object) -> HistoryLibrary:
    """Combine the v2 history with the legacy store; v2 records win conflicts."""
    return history_from_storage(history_data).merge(
        read_legacy_history(legacy_history_data).library
    )


@callback(
    Output(HISTORY_GRID_ID, "rowData"),
    Input("analysis-history-v2", "data"),
    Input("analysis-history", "data"),
)
def populate_history_grid(
    history_data: object, legacy_history_data: object
) -> list[dict[str, object]]:
    """Fill the grid from the v2 history merged with the legacy history."""
    return history_rows(merged_history(history_data, legacy_history_data))


@callback(
    Output("legacy-history-warning", "children"),
    Input("analysis-history", "data"),
)
def legacy_history_warning(data: object) -> str:
    """Report legacy history entries that could not be displayed."""
    result = read_legacy_history(data)
    if result.unreadable or result.skipped:
        logger.warning(
            "Legacy history could not be fully read; skipped=%d unreadable=%s",
            result.skipped,
            result.unreadable,
        )
        return "Some previous analyses could not be displayed. Your original history remains saved."
    return ""


@callback(
    Output(HISTORY_GRID_ID, "rowTransaction"),
    Input(HISTORY_PARTY_EVENT_ID, "data"),
    State("analysis-history-v2", "data"),
    State("analysis-history", "data"),
    prevent_initial_call=True,
)
def toggle_party_history(event, history_data: object, legacy_history_data: object):
    """Expand or collapse one party, resolving its roster from saved server data."""
    if not isinstance(event, dict) or event.get("colId") != "player":
        raise PreventUpdate
    row_id = event.get("rowId")
    expanded = event.get("value")
    if not isinstance(row_id, str) or not isinstance(expanded, bool):
        raise PreventUpdate
    row = next(
        (
            row
            for row in history_rows(merged_history(history_data, legacy_history_data))
            if row["party"] and row["rowId"] == row_id
        ),
        None,
    )
    if row is None:
        raise PreventUpdate
    row["expanded"] = expanded
    if expanded:
        try:
            members = load_party_history_members(row_id.removeprefix("party:"))
            if members is None:
                row["memberError"] = "This saved party is unavailable."
            else:
                row["members"] = party_member_rows(members)
        except Exception:
            logger.exception("Unable to load history members for %s", row_id)
            row["memberError"] = "Unable to load party members."
    return {"update": [row], "async": False}
