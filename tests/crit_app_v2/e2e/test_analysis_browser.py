"""Browser journeys for the player-analysis workflow."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Page, Response

expect = pytest.importorskip("playwright.sync_api").expect

BUILD_URL = "https://xivgear.app/?page=bis|nin|current"
LOG_URL = "https://www.fflogs.com/reports/abcdefghijklmnop?fight=7"
ANALYSIS_URL = re.compile(r".*/analysis/[0-9a-f-]{36}$")


@pytest.fixture
def checked_page(browser_server, page: Page):
    """Block external traffic and fail on browser errors or failed Dash callbacks."""
    errors = []
    local_origin = urlsplit(browser_server).netloc

    def route_request(route):
        if urlsplit(route.request.url).netloc == local_origin:
            route.continue_()
        else:
            route.abort()

    page.route("**/*", route_request)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "response",
        lambda response: errors.append(f"{response.status}: {response.url}")
        if response.status >= 500 and urlsplit(response.url).path.endswith("/_dash-update-component")
        else None,
    )
    yield page
    assert not errors, "\n".join(errors)


def _load_build(page: Page) -> None:
    """Load and select the first synthetic XIVGear set."""
    page.locator("#gearset-url").fill(BUILD_URL)
    page.locator("#gearset-url-button").click()
    page.locator("#xiv-gear-select").click()
    page.get_by_role("option", name="Second test set").click()
    expect(page.locator("#critical-hit-stat-input")).to_have_value("3,606")
    page.locator("#xiv-gear-select").click()
    page.get_by_role("option", name="First test set").click()
    expect(page.locator("#critical-hit-stat-input")).to_have_value("3,605")
    expect(page.locator("#fflogs-url-button")).to_be_enabled()


def _load_encounter(page: Page) -> None:
    """Load the synthetic FFLogs fight and choose its player."""
    page.locator("#fflogs-url").fill(LOG_URL)
    page.locator("#fflogs-url-button").click()
    expect(page.get_by_text("Black Cat (01:40.000)")).to_be_visible()
    page.get_by_label("Browser Tester").check()


def _submit_and_wait(page: Page) -> str:
    """Submit and wait for the analysis callback before returning its URL."""

    def is_submission(response: Response) -> bool:
        """Find the response to a real Analyze button click."""
        if not urlsplit(response.url).path.endswith("/_dash-update-component"):
            return False
        data = response.request.post_data_json
        if not isinstance(data, dict):
            return False
        return any(item.get("id") == "player-analyze-button" and item.get("value") for item in data.get("inputs", []))

    with page.expect_response(is_submission) as callback:
        page.get_by_role("button", name="Analyze rotation").click()
    assert callback.value.status == 200
    target = callback.value.json()["response"]["url"]["pathname"]
    expect(page).to_have_url(re.compile(re.escape(target) + r"$"))
    assert ANALYSIS_URL.fullmatch(page.url)
    return page.url


def test_analysis_reuse_stat_changes_and_history(browser_server, checked_page: Page) -> None:
    """Create, reuse, change, revert, and revisit an analysis through the UI."""
    page = checked_page
    page.goto(f"{browser_server}/analysis")
    _load_build(page)
    _load_encounter(page)
    original = _submit_and_wait(page)
    expect(page.get_by_text("Browser Tester, your crit was...")).to_be_visible()

    assert _submit_and_wait(page) == original
    page.locator("#critical-hit-stat-input").fill("3606")
    changed = _submit_and_wait(page)
    assert changed != original
    expect(page.locator("#critical-hit-stat-input")).to_have_value("3,606")

    page.locator("#critical-hit-stat-input").fill("3605")
    reverted = _submit_and_wait(page)
    assert reverted not in (original, changed)
    assert _submit_and_wait(page) == reverted
    page.get_by_role("link", name="History", exact=True).click()
    expect(page.get_by_role("heading", name="Analysis History")).to_be_visible()
    link = page.locator(f'a[href="{original.removeprefix(browser_server)}"]')
    expect(link).to_be_visible()
    link.click()
    expect(page).to_have_url(original)
    expect(page.get_by_text("Browser Tester, your crit was...")).to_be_visible()
    expect(page.locator("#critical-hit-stat-input")).to_have_value("3,605")


def test_changed_log_url_is_rejected_before_analysis(browser_server, checked_page: Page) -> None:
    """Ask the user to reload a fight if the log URL changes after loading it."""
    page = checked_page
    page.goto(f"{browser_server}/analysis")
    _load_build(page)
    _load_encounter(page)
    page.locator("#fflogs-url").fill(LOG_URL.replace("fight=7", "fight=8"))
    page.get_by_role("button", name="Analyze rotation").click()
    expect(page.get_by_text("Please resubmit the FFLogs URL; the encounter changed.")).to_be_visible()
    expect(page).to_have_url(f"{browser_server}/analysis")


def test_invalid_build_url_can_be_corrected(browser_server, checked_page: Page) -> None:
    """Show invalid-build feedback and allow a corrected build to load."""
    page = checked_page
    page.goto(f"{browser_server}/analysis")
    page.locator("#gearset-url").fill("https://example.com/not-a-build")
    page.locator("#gearset-url-button").click()
    expect(page.get_by_text("Invalid or unsupported URL. Enter a valid Etro or XIVGear build URL.")).to_be_visible()
    _load_build(page)
    expect(page.get_by_text("Invalid or unsupported URL. Enter a valid Etro or XIVGear build URL.")).not_to_be_visible()
    _load_encounter(page)
    _submit_and_wait(page)
    expect(page.get_by_text("Browser Tester, your crit was...")).to_be_visible()
