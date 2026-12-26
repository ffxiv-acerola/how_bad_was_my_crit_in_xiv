"""Application entry point for the next-generation DMC interface."""

from pathlib import Path
from typing import cast

import dash
import dash_mantine_components as dmc
import diskcache
from dash import DiskcacheManager, Input, Output, dcc
from dash.exceptions import DependencyException, PreventUpdate
from flask import Flask, Response, request

from crit_app.config import DASH_CACHE_DIR, DEBUG, REACT_VERSION
from crit_app.logging_config import configure_logging
from crit_app.ui.app_shell import app_header, app_stores
from crit_app.ui.metas import (
    add_canonical_url_meta_tag,
    analysis_page_canonical_url,
    application_meta_tags,
)

configure_logging()

dash._dash_renderer._set_react_version(REACT_VERSION)

PAGES_FOLDER = Path(__file__).parent / "pages"

app = dash.Dash(
    __name__,
    use_pages=True,
    pages_folder=str(PAGES_FOLDER),
    meta_tags=application_meta_tags(),
    background_callback_manager=DiskcacheManager(diskcache.Cache(str(DASH_CACHE_DIR))),
)

app.title = "How bad was my crit in FFXIV?"
server = cast(Flask, app.server)


@server.errorhandler(DependencyException)
def handle_missing_component_asset(error: DependencyException) -> Response:
    """Return an uncached 404 when Dash rejects an unregistered component asset."""
    if not request.path.startswith("/_dash-component-suites/"):
        raise error
    return Response(
        "Not found",
        status=404,
        mimetype="text/plain",
        headers={"Cache-Control": "no-store"},
    )


def add_analysis_canonical_url(response: Response) -> Response:
    """Add the route-specific Open Graph URL to analysis page responses."""
    if response.mimetype == "text/html":
        canonical_url = analysis_page_canonical_url(request.path)
        if canonical_url is not None:
            response.set_data(
                add_canonical_url_meta_tag(
                    response.get_data(as_text=True), canonical_url
                )
            )
    return response


server.after_request(add_analysis_canonical_url)


app.layout = dmc.MantineProvider(
    dmc.AppShell(
        [
            dcc.Location(id="url", refresh=True),
            *app_stores(),
            app_header(),
            dmc.AppShellMain(dash.page_container),
        ],
        header={"height": 56},
    ),
    forceColorScheme="dark",
)


@app.callback(
    Output("url", "pathname"),
    Input("url", "pathname"),
    prevent_initial_call=False,
)
def redirect_legacy_paths(pathname: str) -> str:
    """Redirect the root and legacy history path to their v2 routes."""
    redirects = {"/": "/analysis", "/history": "/analysis_history"}
    if pathname in redirects:
        return redirects[pathname]
    raise PreventUpdate


if __name__ == "__main__":
    app.run(debug=DEBUG)
