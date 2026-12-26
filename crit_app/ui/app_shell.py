"""Application shell: slim header with primary and secondary navigation."""

import dash_mantine_components as dmc
from dash import dcc
from dash_iconify import DashIconify

PRIMARY_LINKS: tuple[tuple[str, str], ...] = (
    ("Analyze", "/analysis"),
    ("Party Analysis", "/party_analysis"),
    ("History", "/analysis_history"),
)
SECONDARY_LINKS: tuple[tuple[str, str], ...] = (
    ("Supported Encounters", "/compatibility"),
    ("About", "/about"),
)

# Set these URLs to enable the community links in the header.
DISCORD_URL: str = "https://discord.gg/cMEFncfxwM"
GITHUB_URL: str = "https://github.com/ffxiv-acerola/how_bad_was_my_crit_in_xiv"

ANALYSIS_HISTORY_STORE_ID = "analysis-history-v2"
LEGACY_ANALYSIS_HISTORY_STORE_ID = "analysis-history"


def navigation_hrefs() -> set[str]:
    """Return every path linked from the header."""
    return {href for _, href in (*PRIMARY_LINKS, *SECONDARY_LINKS)}


def app_stores() -> list[dcc.Store]:
    """Browser stores shared by every page.

    ``analysis-history`` is the legacy app's store; it is only read, to merge
    prior analyses into the history page, and never modified.
    """
    return [
        dcc.Store(id=ANALYSIS_HISTORY_STORE_ID, storage_type="local"),
        dcc.Store(id=LEGACY_ANALYSIS_HISTORY_STORE_ID, storage_type="local"),
    ]


def app_header() -> dmc.AppShellHeader:
    """Build the header with Analyze/History links and a menu for the rest."""
    return dmc.AppShellHeader(
        dmc.Group(
            [
                dmc.Anchor(
                    "How bad was my crit in FFXIV?",
                    href="/analysis",
                    fw=700,
                    underline="never",
                    c="var(--mantine-color-text)",
                ),
                dmc.Group(
                    [
                        dmc.Group(
                            [
                                dmc.Anchor(label, href=href, underline="never")
                                for label, href in PRIMARY_LINKS
                            ],
                            gap="md",
                            visibleFrom="md",
                        ),
                        dmc.Group(
                            [
                                _community_link(
                                    "Discord", "simple-icons:discord", DISCORD_URL
                                ),
                                _community_link(
                                    "GitHub", "simple-icons:github", GITHUB_URL
                                ),
                            ],
                            gap="xs",
                            visibleFrom="md",
                        ),
                        dmc.Menu(
                            [
                                dmc.MenuTarget(
                                    dmc.ActionIcon(
                                        DashIconify(icon="tabler:dots", width=20),
                                        variant="subtle",
                                        color="gray",
                                        attributes={
                                            "root": {"aria-label": "More pages"}
                                        },
                                    )
                                ),
                                dmc.MenuDropdown(
                                    [
                                        *[
                                            dmc.MenuItem(
                                                label, href=href, hiddenFrom="md"
                                            )
                                            for label, href in PRIMARY_LINKS
                                        ],
                                        *[
                                            dmc.MenuItem(label, href=href)
                                            for label, href in SECONDARY_LINKS
                                        ],
                                        *[
                                            dmc.MenuItem(
                                                label,
                                                href=url,
                                                target="_blank",
                                                hiddenFrom="md",
                                            )
                                            for label, url in (
                                                ("Discord", DISCORD_URL),
                                                ("GitHub", GITHUB_URL),
                                            )
                                            if url
                                        ],
                                    ]
                                ),
                            ],
                            position="bottom-end",
                        ),
                    ],
                    gap="md",
                ),
            ],
            justify="space-between",
            h="100%",
            px="md",
        )
    )


def _community_link(
    label: str, icon: str, url: str | None
) -> dmc.Anchor | dmc.ActionIcon:
    """Render an accessible community link or an unconfigured placeholder."""
    graphic = DashIconify(icon=icon, width=20)
    if url is None:
        return dmc.ActionIcon(
            graphic,
            variant="subtle",
            color="gray",
            attributes={"root": {"aria-label": f"{label} link coming soon"}},
        )
    return dmc.Anchor(
        graphic,
        href=url,
        target="_blank",
        anchorProps={"rel": "noopener noreferrer"},
        c="dimmed",
        display="flex",
        style={"alignItems": "center"},
        attributes={"root": {"aria-label": label}},
    )
