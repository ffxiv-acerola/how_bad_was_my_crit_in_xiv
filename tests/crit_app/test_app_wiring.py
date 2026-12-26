"""Tests for application root structure and callback/layout wiring."""

import subprocess
import sys

import dash
import dash_mantine_components as dmc
import pytest
from dash._callback import GLOBAL_CALLBACK_LIST
from dash.exceptions import PreventUpdate

from crit_app import app as app_module
from crit_app.pages import analysis, analysis_history, analytics, party_analysis
from crit_app.ui.app_shell import _community_link, navigation_hrefs


def _components(root):
    """Return every Dash component beneath ``root``, including itself."""
    return list(root._traverse())


def test_missing_component_script_returns_uncached_404(app_database, monkeypatch):
    """A stale chunk URL returns 404 while the registered script still loads."""
    # Isolate Dash's global page registry from the page imports in this module.
    monkeypatch.setenv("DB_URI", str(app_database))
    code = """
from crit_app.app import server

client = server.test_client()
base = "/_dash-component-suites/dash_mantine_components/"
missing = client.get(base + "436.async-LineChart.js")
assert missing.status_code == 404, missing.status_code
assert missing.cache_control.no_store
assert client.get(base + "async-LineChart.js").status_code == 200
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_mantine_provider_wraps_page_container():
    """Every page renders inside a MantineProvider."""
    layout = app_module.app.layout

    assert isinstance(layout, dmc.MantineProvider)
    assert any(component is dash.page_container for component in _components(layout))


def test_pages_folder_is_the_v2_package():
    """The app registers v2 pages, not the legacy ones."""
    assert app_module.PAGES_FOLDER.parts[-2:] == ("crit_app", "pages")
    assert "/analysis" in {page["path"] for page in dash.page_registry.values()}


@pytest.mark.parametrize(
    ("source", "destination"),
    [("/", "/analysis"), ("/history", "/analysis_history")],
    ids=["root", "legacy-history"],
)
def test_legacy_paths_redirect_to_v2(source, destination):
    """Redirect legacy entry points to their current v2 routes."""
    assert app_module.redirect_legacy_paths(source) == destination


def test_other_paths_are_not_redirected():
    """Paths other than the root are left alone."""
    with pytest.raises(PreventUpdate):
        app_module.redirect_legacy_paths("/analysis")


def test_every_callback_id_exists_in_the_rendered_layout(app_database):
    """All static callback Input/Output/State IDs exist in the root or new-analysis layout."""
    ids = {getattr(c, "id", None) for c in _components(app_module.app.layout)}
    for page in (analysis, analysis_history, analytics, party_analysis):
        ids |= {getattr(c, "id", None) for c in _components(page.layout())}
    declared = set()
    for spec in GLOBAL_CALLBACK_LIST:
        for dependency in spec["inputs"] + spec["state"]:
            declared.add(dependency["id"])
        output = spec["output"]
        parts = output[2:-2].split("...") if output.startswith("..") else [output]
        declared.update(part.rsplit(".", 1)[0] for part in parts)

    static_ids = {i for i in declared if isinstance(i, str) and not i.startswith("{")}
    assert len(GLOBAL_CALLBACK_LIST) > 10
    assert static_ids - ids == set()


def test_analysis_button_shows_loading_only_while_submission_runs():
    """Prevent repeat submissions and show progress until the callback finishes."""
    spec = next(
        callback
        for callback in GLOBAL_CALLBACK_LIST
        if {"id": "player-analyze-button", "property": "n_clicks"} in callback["inputs"]
    )
    assert spec["running"] == {
        "running": {
            "player-analyze-button.disabled": True,
            "player-analyze-button.loading": True,
        },
        "runningOff": {
            "player-analyze-button.disabled": False,
            "player-analyze-button.loading": False,
        },
    }


def test_public_navigation_excludes_analytics():
    """All static pages except the unadvertised analytics page appear in navigation."""
    paths = {page["path"] for page in dash.page_registry.values() if "<" not in page["path"] and page["path"] != "/404"}
    assert paths - navigation_hrefs() == {"/analytics"}
    assert navigation_hrefs() - paths == set()


def test_community_link_is_available_when_configured():
    """Community icons become accessible links when their URLs are supplied."""
    placeholder = _community_link("Discord", "simple-icons:discord", None)
    link = _community_link("Discord", "simple-icons:discord", "https://example.com")
    assert isinstance(placeholder, dmc.ActionIcon)
    assert placeholder.attributes["root"]["aria-label"] == "Discord link coming soon"
    assert link.href == "https://example.com"
    assert link.attributes["root"]["aria-label"] == "Discord"
