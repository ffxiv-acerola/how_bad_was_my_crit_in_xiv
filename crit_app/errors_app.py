"""Standalone password-protected dashboard for analysis errors."""

import logging
import os
import sqlite3
from pathlib import Path
from typing import cast

import dash
import dash_ag_grid as dag
import dash_auth
import dash_mantine_components as dmc
from dash import Input, Output, State, dcc, html, no_update
from dash._dash_renderer import _set_react_version
from dash.exceptions import PreventUpdate
from flask import Flask
from pydantic import BaseModel, StrictBool

from crit_app.config import DEBUG, REACT_VERSION
from crit_app.db.error_dashboard import (
    ErrorScope,
    ErrorSyncConflict,
    StatusChange,
    synchronize_errors,
)
from crit_app.logging_config import configure_logging
from crit_app.ui.error_dashboard import COLUMN_DEFS, error_chart, error_rows

configure_logging()
logger = logging.getLogger(__name__)

_set_react_version(REACT_VERSION)
errors_app = dash.Dash(
    __name__,
    url_base_pathname="/errors/",
    assets_folder=str(Path(__file__).parent / "assets"),
)
errors_app.title = "Error dashboard"
error_server = cast(Flask, errors_app.server)


def required_auth_setting(name: str) -> str:
    """Return a required dashboard authentication setting."""
    value = os.environ.get(name)
    if value is None or not value.strip():
        raise ValueError(f"Missing required setting: {name}")
    return value


secret = required_auth_setting("DASH_AUTH_SECRET")
error_server.secret_key = secret
auth = dash_auth.BasicAuth(
    errors_app,
    {
        required_auth_setting("ERROR_DASHBOARD_USERNAME"): required_auth_setting(
            "ERROR_DASHBOARD_PASSWORD"
        )
    },
    secret_key=secret,
)

errors_app.layout = dmc.MantineProvider(
    dmc.Container(
        dmc.Stack(
            [
                dmc.Title("Error dashboard", order=1),
                dmc.Text(
                    "Edit the Resolved checkboxes, then sync to save changes and "
                    "load the latest errors. Filter or sort any column. "
                    "Click an Error or Traceback cell to view and copy its full text."
                ),
                dmc.Button("Sync errors", id="sync-errors"),
                dmc.Alert(id="sync-message", hide=True),
                dcc.Store(id="error-snapshot"),
                dcc.Graph(id="error-run-chart"),
                dag.AgGrid(
                    id="errors-grid",
                    rowData=[],
                    columnDefs=COLUMN_DEFS,
                    defaultColDef={"sortable": True, "filter": True, "resizable": True},
                    dashGridOptions={
                        "theme": {"function": "mantineQuartz(themeQuartz, agGrid)"},
                        "pagination": True,
                        "paginationPageSize": 25,
                        "paginationPageSizeSelector": [25, 50, 100],
                        "stopEditingWhenCellsLoseFocus": True,
                    },
                    style={"height": "650px", "width": "100%"},
                ),
                dmc.Modal(
                    dmc.Stack(
                        [
                            dmc.CopyButton(
                                "Copy",
                                id="error-detail-copy",
                                value="",
                                copiedChildren="Copied",
                                w="fit-content",
                            ),
                            html.Pre(
                                id="error-detail-text",
                                style={
                                    "fontFamily": "monospace",
                                    "lineHeight": "1.25",
                                    "whiteSpace": "pre",
                                    "overflow": "auto",
                                    "maxHeight": "65vh",
                                    "margin": 0,
                                },
                            ),
                        ]
                    ),
                    id="error-detail-modal",
                    title="Error details",
                    size="xxl",
                    opened=False,
                ),
            ],
            gap="md",
        ),
        fluid=True,
        py="xl",
    ),
    forceColorScheme="dark",
)


@errors_app.callback(
    Output("error-detail-modal", "opened"),
    Output("error-detail-modal", "title"),
    Output("error-detail-text", "children"),
    Output("error-detail-copy", "value"),
    Input("errors-grid", "cellClicked"),
    prevent_initial_call=True,
)
def show_error_detail(
    clicked: dict[str, object] | None,
) -> tuple[bool, str, str, str]:
    """Open the full error or traceback without changing grid edits."""
    if not clicked:
        raise PreventUpdate
    column = clicked.get("colId")
    if not isinstance(column, str):
        raise PreventUpdate
    title = {"error_message": "Error", "traceback": "Traceback"}.get(column)
    text = clicked.get("value")
    if title is None or not isinstance(text, str):
        raise PreventUpdate
    return True, title, text, text


class EditedRow(BaseModel):
    """The editable fields and identity supplied by an AG Grid row."""

    scope: ErrorScope
    error_id: str
    resolved: StrictBool


class SnapshotRow(BaseModel):
    """The database version needed to safely apply an edited status."""

    scope: ErrorScope
    error_id: str
    error_ts: str
    error_active: StrictBool


def status_changes(
    rows: list[dict[str, object]], snapshot: list[dict[str, object]]
) -> list[StatusChange]:
    """Identify edits without overwriting unchanged rows from the snapshot."""
    original_rows = [SnapshotRow.model_validate(row) for row in snapshot]
    originals = {(row.scope, row.error_id): row for row in original_rows}
    if len(originals) != len(snapshot) or len(rows) != len(snapshot):
        raise ValueError("The dashboard snapshot is incomplete.")
    changes: list[StatusChange] = []
    seen: set[tuple[ErrorScope, str]] = set()
    for row in rows:
        edit = EditedRow.model_validate(row)
        key = (edit.scope, edit.error_id)
        if key in seen or key not in originals:
            raise ValueError("The dashboard contains invalid rows.")
        seen.add(key)
        original = originals[key]
        active = not edit.resolved
        if active != original.error_active:
            changes.append(
                StatusChange(
                    error_id=original.error_id,
                    scope=original.scope,
                    error_ts=original.error_ts,
                    original_active=original.error_active,
                    active=active,
                )
            )
    return changes


@errors_app.callback(
    Output("errors-grid", "rowData"),
    Output("error-snapshot", "data"),
    Output("error-run-chart", "figure"),
    Output("sync-message", "children"),
    Output("sync-message", "color"),
    Output("sync-message", "hide"),
    Input("sync-errors", "n_clicks"),
    State("errors-grid", "rowData"),
    State("error-snapshot", "data"),
)
def sync_dashboard(
    n_clicks: int | None,
    rows: list[dict[str, object]] | None,
    snapshot: list[dict[str, object]] | None,
) -> tuple[object, object, object, object, object, bool]:
    """Save pending edits and reload the grid, retaining edits on failure."""
    try:
        if n_clicks and snapshot is None and rows:
            raise ValueError("The dashboard has not loaded successfully.")
        changes = status_changes(rows or [], snapshot or []) if n_clicks else []
        errors = synchronize_errors(changes)
    except ErrorSyncConflict:
        return (
            no_update,
            no_update,
            no_update,
            "An edited error changed or was removed since loading. Reload the page "
            "to see the latest data; unsaved edits will be lost.",
            "red",
            False,
        )
    except (ValueError, KeyError, TypeError, sqlite3.Error):
        logger.exception("Could not synchronize the error dashboard")
        return (
            no_update,
            no_update,
            no_update,
            "Sync failed. Your edits have not been saved; check the server logs.",
            "red",
            False,
        )
    grid_rows = error_rows(errors)
    versions = [
        {
            "scope": error.scope,
            "error_id": error.error_id,
            "error_ts": error.error_ts,
            "error_active": error.error_active,
        }
        for error in errors
    ]
    return (
        grid_rows,
        versions,
        error_chart(errors),
        "Errors synchronized.",
        "green",
        False,
    )


if __name__ == "__main__":
    errors_app.run(debug=DEBUG, port=8051)
