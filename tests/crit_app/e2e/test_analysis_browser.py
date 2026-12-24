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
    expect(page.locator(".test-devtools-error-count")).to_have_count(0)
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


def test_mobile_navigation_fits_header_and_exposes_links(browser_server, checked_page: Page) -> None:
    """Keep the mobile header within its bounds and expose navigation in the menu."""
    page = checked_page
    page.set_viewport_size({"width": 320, "height": 700})
    page.goto(f"{browser_server}/analysis")
    header = page.locator("header")
    expect(page.get_by_role("button", name="More pages")).to_be_visible()
    assert header.evaluate(
        "element => [...element.querySelectorAll('a, button')].filter(item => item.getClientRects().length)"
        ".every(item => { const r = item.getBoundingClientRect(); const h = element.getBoundingClientRect(); "
        "return r.left >= 0 && r.right <= innerWidth && r.top >= h.top && r.bottom <= h.bottom; })"
    )
    page.get_by_role("button", name="More pages").click()
    for label in ("Analyze", "Party Analysis", "History", "Supported Encounters", "About", "Discord", "GitHub"):
        expect(page.get_by_role("menuitem", name=label, exact=True)).to_be_visible()


def test_desktop_navigation_remains_visible(browser_server, checked_page: Page) -> None:
    """Keep the primary links and community icons visible on desktop."""
    page = checked_page
    page.set_viewport_size({"width": 1024, "height": 700})
    page.goto(f"{browser_server}/analysis")
    for label in ("Analyze", "Party Analysis", "History"):
        expect(page.get_by_role("link", name=label, exact=True)).to_be_visible()
    for label in ("Discord", "GitHub"):
        expect(page.get_by_role("link", name=label, exact=True)).to_have_attribute("href", re.compile(r"^https://"))


def test_desktop_community_icons_align_with_navigation(browser_server, checked_page: Page) -> None:
    """Vertically center the community icons alongside the navigation links."""
    page = checked_page
    page.set_viewport_size({"width": 1024, "height": 700})
    page.goto(f"{browser_server}/analysis")
    expect(page.get_by_role("link", name="History", exact=True)).to_be_visible()
    # External Iconify requests are blocked in this suite; use a same-size SVG.
    for label in ("Discord", "GitHub"):
        icon = page.get_by_role("link", name=label, exact=True)
        icon.evaluate("element => { element.innerHTML = '<svg width=20 height=20></svg>'; }")
        offset = icon.evaluate(
            "element => { const icon = element.querySelector('svg').getBoundingClientRect(); "
            "const text = [...document.querySelectorAll('header a')].find(a => a.textContent === 'History')"
            ".getBoundingClientRect(); return Math.abs((icon.top + icon.bottom - text.top - text.bottom) / 2); }"
        )
        assert offset <= 1


def test_history_party_expansion_has_no_grid_warnings(browser_server, checked_page: Page) -> None:
    """Expand a saved party without AG Grid template or invalid-option warnings."""
    page = checked_page
    messages = []
    page.on("console", lambda message: messages.append(message.text) if message.type in ("error", "warning") else None)
    page.goto(f"{browser_server}/analysis_history")
    expect(page.get_by_text("No analyses yet.", exact=True)).to_be_visible()
    page.evaluate(
        """() => localStorage.setItem('analysis-history', JSON.stringify([{
            analysis_id: 'missing-party', analysis_scope: 'Party Analysis',
            analysis_datetime: '2025-04-10T11:30:00.000000', log_datetime: '2025-04-09T20:00:00.000000',
            encounter_short_name: 'p9s', kill_time: '01:05.500', job: 'war', player_name: 'Legacy',
            analysis_percentile: 0.25, hierarchy: 'Parent', hierarchy_id: null
        }]))"""
    )
    page.reload()
    button = page.locator(".history-party-toggle")
    expect(button).to_be_visible()
    button.click()
    expect(page.get_by_text("This saved party is unavailable.")).to_be_visible()
    button.click()
    expect(page.get_by_text("This saved party is unavailable.")).to_have_count(0)
    assert not [
        message
        for message in messages
        if "overlayNoRowsTemplate" in message
        or "cellRendererData" in message
        or "Blocked a string that AG Grid" in message
    ]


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
    assert reverted == original
    assert _submit_and_wait(page) == reverted
    page.get_by_role("link", name="History", exact=True).click()
    expect(page.get_by_role("heading", name="Analysis History")).to_be_visible()
    link = page.locator(f'a[href="{original.removeprefix(browser_server)}"]')
    expect(link).to_be_visible()
    link.click()
    expect(page).to_have_url(original)
    expect(page.get_by_text("Browser Tester, your crit was...")).to_be_visible()
    expect(page.locator("#critical-hit-stat-input")).to_have_value("3,605")


def test_saved_player_recompute_shows_status(browser_server, checked_page: Page, tmp_path, monkeypatch) -> None:
    """Show the rerun card while the browser waits for refreshed results."""
    from crit_app.db import connection
    from crit_app.db.player_analysis import flag_player_recompute

    page = checked_page
    page.goto(f"{browser_server}/analysis")
    _load_build(page)
    _load_encounter(page)
    original = _submit_and_wait(page)
    expect(page.get_by_text("Browser Tester, your crit was...")).to_be_visible()
    monkeypatch.setattr(connection, "DB_URI", tmp_path / "reports.db")
    flag_player_recompute(original.rsplit("/", 1)[1])

    def hold_result(route):
        """Check the visible status before delivering the result response."""
        if "player-recompute" in route.request.post_data_json["output"]:
            expect(page.get_by_text("Running your analysis again…")).to_be_visible()
        route.continue_()

    page.route("**/_dash-update-component", hold_result)
    page.reload()
    expect(page.get_by_text("Browser Tester, your crit was...")).to_be_visible()
    expect(page.get_by_text("Running your analysis again…")).to_have_count(0)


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


@pytest.mark.parametrize(
    "path",
    ["/analysis", "/party_analysis", "/analysis_history", "/analytics", "/compatibility", "/about"],
    ids=["player", "party", "history", "analytics", "compatibility", "about"],
)
def test_pages_have_no_dash_debug_layout_errors(browser_server, checked_page: Page, path: str) -> None:
    """Check callback wiring in Dash debug mode for each main page."""
    checked_page.goto(f"{browser_server}{path}")
    expect(checked_page.locator(".dash-debug-menu__outer")).to_be_visible()
    expect(checked_page.locator(".test-devtools-error-count")).to_have_count(0)


def test_party_encounter_displays_grid_without_player_selection(browser_server, checked_page: Page) -> None:
    """Show each player and a font-rendered job icon in the build grid."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    content = page.locator(
        "#party-inputs > .mantine-Accordion-item > .mantine-Accordion-panel > .mantine-Accordion-content"
    )
    for side in ("top", "right", "bottom", "left"):
        assert (
            content.evaluate(
                "(element, side) => parseFloat(getComputedStyle(element).getPropertyValue('padding-' + side))", side
            )
            > 0
        )
    page.locator("#party-fflogs-url").fill(LOG_URL)
    page.locator("#party-fflogs-url-button").click()
    expect(page.get_by_text("Black Cat (01:40.000)")).to_be_visible()
    grid = page.locator("#party-quick-build-grid")
    expect(grid.get_by_text("Browser Tester")).to_be_visible()
    expect(grid.get_by_text("Second Tester")).to_be_visible()
    icons = grid.locator('td[data-dash-column="job"]')
    expect(icons).to_have_count(2)
    expect(icons.first).to_have_text("nin")
    expect(icons.first).to_have_css("font-family", "job-icons")
    assert page.evaluate("document.fonts.check('16px \"job-icons\"')")
    expect(page.get_by_role("radio")).to_have_count(0)


def test_blank_party_form_has_no_null_input_warning(browser_server, checked_page: Page) -> None:
    """Render a new party form without React's null input value warning."""
    page = checked_page
    messages = []
    page.on("console", lambda message: messages.append(message.text) if message.type == "error" else None)
    page.goto(f"{browser_server}/party_analysis")
    expect(page.get_by_role("textbox", name="Log URL")).to_be_visible()
    expect(page.get_by_role("textbox", name="Log URL")).to_have_value("")
    assert not [message for message in messages if "value" in message and "should not be null" in message]
    expect(page.locator(".test-devtools-error-count")).to_have_count(0)


def test_party_quick_build_grid_accepts_links(browser_server, checked_page: Page) -> None:
    """Enter independent gearset links for players with the same job."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    grid = page.locator("#party-quick-build-grid")
    expect(grid).not_to_be_visible()
    page.locator("#party-fflogs-url").fill(LOG_URL)
    page.locator("#party-fflogs-url-button").click()
    expect(grid).to_be_visible()
    expect(page.get_by_text("?onlySetIndex=N", exact=True)).to_be_visible()
    expect(page.get_by_text("&onlySetIndex=N", exact=True)).to_be_visible()
    expect(page.locator("#party-build-readiness")).to_have_text("0 of 2 builds ready")
    rows = grid.locator("tbody tr:has(td[data-dash-row])")
    expect(rows).to_have_count(2)
    for row, name, url in zip(
        [rows.nth(0), rows.nth(1)],
        ["Browser Tester", "Second Tester"],
        ["https://etro.gg/gearset/first", "https://xivgear.app/?page=second"],
        strict=True,
    ):
        expect(row.locator('[data-dash-column="player_name"]')).to_have_text(name)
        cell = row.locator('[data-dash-column="gearset_url"]')
        cell.click()
        cell.locator("input, textarea").fill(url)
        cell.locator("input, textarea").press("Enter")
        expect(cell).to_have_text(url)


def test_party_quick_build_pastes_multiple_links_and_prepares_analysis(
    browser_server, checked_page: Page, tmp_path, monkeypatch
) -> None:
    """Paste eight links, complete the analysis, and reopen or rebuild its inputs."""
    from crit_app.db import connection
    from crit_app.db.party_analysis import flag_party_report_recompute

    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    page.locator("#party-fflogs-url").fill(LOG_URL.replace("fight=7", "fight=9"))
    page.locator("#party-fflogs-url-button").click()
    rows = page.locator("#party-quick-build-grid tbody tr:has(td[data-dash-row])")
    expect(rows).to_have_count(8)
    links = [BUILD_URL + f"&selectedIndex={index % 2}" for index in range(8)]
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=browser_server)
    page.evaluate("text => navigator.clipboard.writeText(text)", "\n".join(links))
    rows.nth(0).locator('[data-dash-column="gearset_url"]').click()
    page.keyboard.press("Control+V")
    for index, link in enumerate(links):
        expect(rows.nth(index).locator('[data-dash-column="gearset_url"]')).to_have_text(link)
    page.get_by_role("button", name="Fetch gearsets").click()
    expect(page.locator("#party-build-readiness")).to_have_text("8 of 8 builds ready")
    analyze = page.get_by_role("button", name="Analyze party")
    analyze.click()
    expect(analyze).to_be_disabled()
    status = page.locator("#party-progress-status")
    expect(status).to_contain_text("Analyzing", timeout=10_000)
    page.wait_for_url("**/party_analysis/*", timeout=20_000)
    expect(page.get_by_role("heading", name="Party Crit RNG Results")).to_be_visible()
    expect(page.locator("#party-rotation-dps-graph")).to_be_visible()
    expect(page.locator("#rotation-dps-graph")).to_be_visible()
    expect(page.get_by_role("link", name="Open player analysis")).to_have_attribute("href", re.compile(r"/analysis/.+"))
    inputs = page.get_by_role("button", name=re.compile("Edit analysis inputs"))
    expect(inputs).to_have_attribute("aria-expanded", "false")
    expect(analyze).not_to_be_visible()

    page.reload()
    expect(page.locator("#party-rotation-dps-graph")).to_be_visible()
    expect(inputs).to_have_attribute("aria-expanded", "false")
    inputs.click()
    expect(analyze).to_be_visible()
    expect(analyze).to_be_enabled()
    expect(page.locator("#party-build-readiness")).to_have_text("8 of 8 builds ready")
    inputs.click()
    expect(analyze).not_to_be_visible()
    expect(page.locator("#party-kill-time-graph")).to_have_count(0)
    expect(page.get_by_role("button", name="Copy analysis link")).to_be_enabled()
    link = page.get_by_role("link", name="Open player analysis")
    original_href = link.get_attribute("href")
    page.get_by_role("combobox", name="Party member").click()
    page.get_by_role("option").last.click()
    expect(link).not_to_have_attribute("href", original_href)
    expect(page.locator("#rotation-dps-graph")).to_be_visible()

    monkeypatch.setattr(connection, "DB_URI", tmp_path / "reports.db")
    flag_party_report_recompute(page.url.rsplit("/", 1)[1])
    page.reload()
    expect(inputs).to_have_attribute("aria-expanded", "true")
    expect(status).to_be_visible()
    expect(page.locator("#party-rotation-dps-graph")).to_be_visible(timeout=20_000)
    expect(inputs).to_have_attribute("aria-expanded", "false")
    expect(analyze).not_to_be_visible()

    party_path = urlsplit(page.url).path
    page.get_by_role("link", name="History", exact=True).click()
    expect(page.get_by_role("heading", name="Analysis History")).to_be_visible()
    party_link = page.locator(f'a[href="{party_path}"]')
    expect(party_link).to_have_count(1)
    members = page.get_by_role("button", name="8 players")
    expect(members).to_have_attribute("aria-expanded", "false")
    members.click()
    expect(members).to_have_attribute("aria-expanded", "true")
    member_links = page.locator(".history-party-members a")
    expect(member_links).to_have_count(8)
    assert len(set(member_links.evaluate_all("links => links.map(link => link.getAttribute('href'))"))) == 8
    expect(page.locator(".history-member-percentile").first).to_have_text(re.compile(r"\d+%"))
    members.click()
    expect(member_links).to_have_count(0)
    members.click()
    expect(member_links).to_have_count(8)
    member_links.first.click()
    expect(page).to_have_url(ANALYSIS_URL)


def test_party_build_accordion_groups_roles_and_allows_stat_entry(browser_server, checked_page: Page) -> None:
    """Open independent player builds in role order and enter role-specific stats."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    page.locator("#party-fflogs-url").fill(LOG_URL.replace("fight=7", "fight=8"))
    page.locator("#party-fflogs-url-button").click()
    builds = page.locator("#party-job-builds")
    builds.get_by_role("button", name="Job stat input guidance").hover()
    expect(page.get_by_text("Do not include the party composition bonus in main stat.")).to_be_visible()
    first_player = builds.get_by_role("button", name=re.compile("Browser Tester"))
    expect(first_player).to_contain_text("Incomplete")
    expect(builds.get_by_role("heading", level=4)).to_have_text(
        ["Tank", "Healer", "Melee", "Physical Ranged", "Magical Ranged"]
    )
    expect(page.get_by_role("button", name="Fetch gearsets")).to_be_enabled()
    for name in ["Tank Tester", "Healer Tester", "Browser Tester", "Second Tester", "Ranged Tester", "Caster Tester"]:
        builds.get_by_role("button", name=re.compile(name)).click()
    expect(builds.get_by_label("Tenacity")).to_have_count(1)
    expect(builds.get_by_label("Mind")).to_have_count(1)
    expect(builds.get_by_label("Spell speed")).to_have_count(2)
    expect(builds.get_by_label("Skill speed")).to_have_count(4)
    melee_stats = builds.get_by_label("Dexterity")
    melee_stats.nth(0).fill("4000")
    melee_stats.nth(1).fill("4100")
    expect(melee_stats.nth(0)).to_have_value("4,000")
    expect(melee_stats.nth(1)).to_have_value("4,100")
    melee_stats.nth(0).fill("1")
    expect(builds.get_by_text(re.compile("main_stat must be between"))).to_be_visible()
    expect(first_player).to_contain_text("Needs attention")
    melee_stats.nth(0).fill("4000")
    expect(builds.get_by_text(re.compile("main_stat must be between"))).to_have_count(0)
    expect(first_player).to_contain_text("Incomplete")


def test_party_build_toggle_expands_and_collapses_all(browser_server, checked_page: Page) -> None:
    """Toggle every role and reflect individual changes in the button label."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    page.locator("#party-fflogs-url").fill(LOG_URL.replace("fight=7", "fight=8"))
    page.locator("#party-fflogs-url-button").click()
    builds = page.locator("#party-job-builds")
    toggle = builds.get_by_role("button", name="Expand all")
    expect(toggle).to_be_visible()
    toggle.click()
    controls = builds.get_by_role("button", name=re.compile("Tester"))
    expect(controls).to_have_count(6)
    for control in controls.all():
        expect(control).to_have_attribute("aria-expanded", "true")
    toggle = builds.get_by_role("button", name="Collapse all")
    expect(toggle).to_be_visible()
    controls.first.click()
    toggle = builds.get_by_role("button", name="Expand all")
    expect(toggle).to_be_visible()
    toggle.click()
    builds.get_by_role("button", name="Collapse all").click()
    for control in controls.all():
        expect(control).to_have_attribute("aria-expanded", "false")


def test_party_fetch_builds_reports_errors_and_refetches(browser_server, checked_page: Page) -> None:
    """Load a selected set, report an unselected sheet, and overwrite on refetch."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    page.locator("#party-fflogs-url").fill(LOG_URL)
    page.locator("#party-fflogs-url-button").click()
    grid = page.locator("#party-quick-build-grid")
    rows = grid.locator("tbody tr:has(td[data-dash-row])")
    expect(rows).to_have_count(2)
    for row, url in zip([rows.nth(0), rows.nth(1)], [BUILD_URL + "&selectedIndex=0", BUILD_URL], strict=True):
        cell = row.locator('[data-dash-column="gearset_url"]')
        cell.click()
        cell.locator("input, textarea").fill(url)
        cell.locator("input, textarea").press("Enter")
    page.get_by_role("button", name="Fetch gearsets").click()
    warning = page.locator("#party-build-warning")
    expect(warning).to_contain_text("Second Tester")
    expect(warning).to_contain_text("specific set")
    expect(page.locator("#party-job-builds").get_by_role("button", name=re.compile("Browser Tester"))).to_contain_text(
        "Ready"
    )
    expect(page.locator("#party-job-builds").get_by_role("button", name=re.compile("Second Tester"))).to_contain_text(
        "Incomplete"
    )
    expect(page.locator("#party-build-readiness")).to_have_text("1 of 2 builds ready")
    page.get_by_role("button", name="Analyze party").click()
    expect(page.locator("#party-analysis-feedback")).to_have_text(
        "Complete all player builds before analyzing the party."
    )
    warning.locator("button").click()
    expect(warning).not_to_be_visible()
    builds = page.locator("#party-job-builds")
    builds.get_by_role("button", name=re.compile("Browser Tester")).click()
    builds.get_by_role("button", name=re.compile("Second Tester")).click()
    critical = builds.get_by_label("Critical hit")
    expect(critical.nth(0)).to_have_value("3,605")
    critical.nth(1).fill("2222")
    cell = rows.nth(0).locator('[data-dash-column="gearset_url"]')
    cell.click()
    cell.locator("input, textarea").fill(BUILD_URL + "&selectedIndex=1")
    cell.locator("input, textarea").press("Enter")
    cell = rows.nth(1).locator('[data-dash-column="gearset_url"]')
    cell.click()
    cell.locator("input, textarea").fill("")
    cell.locator("input, textarea").press("Enter")
    page.get_by_role("button", name="Fetch gearsets").click()
    expect(critical.nth(0)).to_have_value("3,606")
    expect(critical.nth(1)).to_have_value("2,222")
    expect(warning).not_to_be_visible()
    cell = rows.nth(1).locator('[data-dash-column="gearset_url"]')
    cell.click()
    cell.locator("input, textarea").fill(BUILD_URL + "&selectedIndex=0")
    cell.locator("input, textarea").press("Enter")
    page.get_by_role("button", name="Fetch gearsets").click()
    expect(builds.get_by_role("button", name=re.compile("Second Tester"))).to_contain_text("Ready")
    expect(page.locator("#party-build-readiness")).to_have_text("2 of 2 builds ready")


def test_party_fetch_disables_editing_and_shows_spinner(browser_server, checked_page: Page) -> None:
    """Show progress and keep build and encounter inputs stable during a fetch."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    page.locator("#party-fflogs-url").fill(LOG_URL)
    page.locator("#party-fflogs-url-button").click()
    cell = page.locator("#party-quick-build-grid tbody tr:has(td[data-dash-row])").first.locator(
        '[data-dash-column="gearset_url"]'
    )
    cell.click()
    cell.locator("input, textarea").fill(BUILD_URL + "&selectedIndex=0&slow=1")
    cell.locator("input, textarea").press("Enter")
    builds = page.locator("#party-job-builds")
    builds.get_by_role("button", name=re.compile("Browser Tester")).click()
    critical = builds.get_by_label("Critical hit").first
    critical.fill("2200")
    button = page.get_by_role("button", name="Fetch gearsets")
    button.click()
    expect(button).to_be_disabled()
    expect(button.locator(".mantine-Button-loader")).to_be_visible()
    expect(page.locator("#party-fflogs-url")).to_be_disabled()
    expect(page.locator("#party-fflogs-url-button")).to_be_disabled()
    expect(critical).to_be_disabled()
    cell.click()
    expect(cell.locator("input, textarea")).to_have_count(0)
    expect(button).to_be_enabled(timeout=10000)
    expect(critical).to_have_value("3,605")
    expect(critical).to_be_enabled()


def test_failed_encounter_load_preserves_party_inputs(browser_server, checked_page: Page) -> None:
    """Keep links and stats after a bad URL, then replace them on a successful load."""
    page = checked_page
    page.goto(f"{browser_server}/party_analysis")
    log_input = page.locator("#party-fflogs-url")
    log_input.fill(LOG_URL)
    page.locator("#party-fflogs-url-button").click()
    cell = page.locator("#party-quick-build-grid tbody tr:has(td[data-dash-row])").first.locator(
        '[data-dash-column="gearset_url"]'
    )
    cell.click()
    cell.locator("input, textarea").fill(BUILD_URL + "&selectedIndex=0")
    cell.locator("input, textarea").press("Enter")
    builds = page.locator("#party-job-builds")
    builds.get_by_role("button", name=re.compile("Browser Tester")).click()
    critical = builds.get_by_label("Critical hit").first
    critical.fill("2200")
    log_input.fill("https://example.com/invalid")
    page.locator("#party-fflogs-url-button").click()
    expect(page.locator("#party-fflogs-url-error")).to_be_visible()
    expect(page.get_by_text("Black Cat (01:40.000)")).to_be_visible()
    expect(cell).to_have_text(BUILD_URL + "&selectedIndex=0")
    expect(critical).to_have_value("2,200")
    page.get_by_role("button", name="Fetch gearsets").click()
    expect(page.locator("#party-build-warning")).to_contain_text("resubmit the FFLogs URL")
    expect(critical).to_have_value("2,200")
    log_input.fill(LOG_URL.replace("fight=7", "fight=8"))
    page.locator("#party-fflogs-url-button").click()
    expect(page.locator("#party-quick-build-grid tbody tr:has(td[data-dash-row])")).to_have_count(6)
    expect(page.locator("#party-build-readiness")).to_have_text("0 of 6 builds ready")
