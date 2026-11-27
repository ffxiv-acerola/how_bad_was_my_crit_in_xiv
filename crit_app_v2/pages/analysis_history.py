"""Page listing the analyses previously run in this browser."""

import dash
import dash_ag_grid as dag
import dash_mantine_components as dmc
from dash import Input, Output, callback

from crit_app_v2.analysis_history import (
    HistoryLibrary,
    history_from_storage,
    read_legacy_history,
)
from crit_app_v2.ui.analysis_history import COLUMN_DEFS, HISTORY_GRID_ID, history_rows

dash.register_page(__name__, path="/analysis_history")


def layout() -> dmc.Container:
    """Render the history grid; rows are filled from the browser stores."""
    return dmc.Container(
        dmc.Stack(
            [
                dmc.Title("Analysis History", order=2),
                dmc.Text(
                    "This page keeps track of your previous analyses. Sort or "
                    "filter by any column, or follow a link to revisit one.",
                    c="dimmed",
                ),
                dag.AgGrid(
                    id=HISTORY_GRID_ID,
                    rowData=[],
                    columnDefs=COLUMN_DEFS,
                    defaultColDef={"sortable": True, "filter": True, "resizable": True},
                    dashGridOptions={
                        "theme": {"function": "themeQuartz.withPart(colorSchemeDark)"},
                        "pagination": True,
                        "paginationPageSize": 25,
                        "paginationPageSizeSelector": [25, 50, 100],
                        "domLayout": "autoHeight",
                        "suppressCellFocus": True,
                        "overlayNoRowsTemplate": "No analyses yet.",
                    },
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
