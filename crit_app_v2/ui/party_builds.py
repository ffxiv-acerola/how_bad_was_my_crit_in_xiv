"""Quick gearset-link input for an encounter's party."""

from collections.abc import Mapping

import dash_mantine_components as dmc
from dash import dash_table, dcc, html
from dash.types import NumberType

from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer
from crit_app_v2.game_data import (
    JOB_SPECS,
    MAIN_STAT_SPEC,
    ROLE_SPECS,
    STAT_INPUTS,
    Role,
    Stats,
)
from crit_app_v2.ui.job_stats import job_stats_guidance, stat_input

_STAT_ORDER = (
    Stats.MAIN_STAT,
    Stats.DETERMINATION,
    Stats.SPEED_STAT,
    Stats.CRITICAL_HIT,
    Stats.DIRECT_HIT,
    Stats.WEAPON_DAMAGE,
    Stats.TENACITY,
)


def _player_build(
    player: EncounterPlayer, values: Mapping[Stats, int] | None = None
) -> dmc.AccordionItem:
    """Create a player's job-stats panel using their FFLogs player ID."""
    values = values or {}
    stat_fields = [
        dmc.GridCol(
            stat_input(
                value=values.get(stat),
                stat_input=STAT_INPUTS[stat],
                role=player.role,
                input_id={
                    "type": "party-stat",
                    "player_id": player.player_id,
                    "stat": stat.value,
                },
                main_stat_label=MAIN_STAT_SPEC[
                    JOB_SPECS[player.job].main_stat
                ].display_name
                if stat is Stats.MAIN_STAT
                else None,
            ),
            span={"base": 12, "sm": 6, "md": 4},
        )
        for stat in _STAT_ORDER
        if stat is not Stats.TENACITY or ROLE_SPECS[player.role].requires_tenacity
    ]
    job = JOB_SPECS[player.job]
    return dmc.AccordionItem(
        [
            dmc.AccordionControl(
                dmc.Group(
                    [
                        dmc.Text(
                            job.icon_glyph,
                            span=True,
                            size="xl",
                            style={"fontFamily": "job-icons"},
                        ),
                        dmc.Text(player.player_name),
                        dmc.Badge(
                            "Incomplete",
                            id={
                                "type": "party-build-status",
                                "player_id": player.player_id,
                            },
                            color="gray",
                            variant="light",
                            size="sm",
                            ml="auto",
                        ),
                    ],
                    gap="xs",
                )
            ),
            dmc.AccordionPanel(dmc.Grid(stat_fields, gap="md")),
        ],
        value=str(player.player_id),
    )


def party_build_accordion(
    encounter: Encounter, builds: Mapping[int, Mapping[Stats, int]] | None = None
) -> dmc.Stack:
    """Group player build panels by combat role in the standard party order."""
    players_by_role = encounter.players_by_role()
    builds = builds or {}
    sections = [
        dmc.Stack(
            [
                dmc.Title(role.value, order=4),
                dmc.Accordion(
                    [
                        _player_build(player, builds.get(player.player_id, {}))
                        for player in players_by_role[role]
                    ],
                    id={"type": "party-role-accordion", "role": role.value},
                    multiple=True,
                    keepMountedMode="display-none",
                    value=[],
                ),
            ],
            gap="xs",
        )
        for role in (
            Role.TANK,
            Role.HEALER,
            Role.MELEE,
            Role.PHYSICAL_RANGED,
            Role.MAGICAL_RANGED,
        )
        if players_by_role[role]
    ]
    return dmc.Stack(sections, gap="md")


def quick_build_rows(
    encounter: Encounter,
) -> list[dict[str | float | int, str | NumberType | bool]]:
    """Create an editable link row for each player in roster order."""
    return [
        {
            "player_id": player.player_id,
            "job": JOB_SPECS[player.job].icon_glyph,
            "job_name": JOB_SPECS[player.job].display_name,
            "player_name": player.player_name,
            "gearset_url": "",
        }
        for players in encounter.players_by_role().values()
        for player in players
    ]


def quick_build_columns(*, editable: bool = True) -> list[dash_table.DataTable.Columns]:
    """Return table columns with gearset editing enabled or suspended."""
    return [
        {"name": "Job", "id": "job", "editable": False},
        {"name": "Player", "id": "player_name", "editable": False},
        {"name": "Gearset link", "id": "gearset_url", "editable": editable},
    ]


def quick_build_input(
    encounter: Encounter | None = None,
    builds: Mapping[int, Mapping[Stats, int]] | None = None,
    *,
    rebuild_id: str | None = None,
) -> dmc.Box:
    """Create the editable gearset grid and render builds for a loaded encounter.

    Parameters
    ----------
    encounter
        Loaded encounter containing the party roster, if available.
    builds
        Optional prefilled stats keyed by player ID and stat enum.
    rebuild_id
        Saved party ID when its results need rebuilding.

    Returns
    -------
    dmc.Box
        Quick-build input, player build forms and analysis progress components.
    """
    return dmc.Box(
        dmc.Stack(
            [
                dcc.Store(id="party-loaded-builds"),
                dmc.Divider(),
                dmc.Stack(
                    [
                        dmc.Title("Quick build input", order=3),
                        dmc.Text(
                            "Paste a link for each player, then fetch gearsets. You can also enter stats manually below.",
                            c="dimmed",
                            size="sm",
                        ),
                        dmc.Text(
                            [
                                "XIVGear links must identify a specific set. Add ",
                                dmc.Code("?onlySetIndex=N"),
                                " to the URL, or ",
                                dmc.Code("&onlySetIndex=N"),
                                " if it already has a query string.",
                            ],
                            c="dimmed",
                            size="sm",
                        ),
                        dash_table.DataTable(
                            id="party-quick-build-grid",
                            data=quick_build_rows(encounter) if encounter else [],
                            columns=quick_build_columns(),
                            editable=True,
                            sort_action="none",
                            style_table={"width": "100%", "overflowX": "auto"},
                            style_cell={
                                "backgroundColor": "var(--mantine-color-body)",
                                "color": "var(--mantine-color-text)",
                                "border": "1px solid var(--mantine-color-default-border)",
                                "fontFamily": "var(--mantine-font-family)",
                                "fontSize": "var(--mantine-font-size-sm)",
                                "padding": "10px 12px",
                                "textAlign": "left",
                                "height": "46px",
                                "overflow": "hidden",
                                "textOverflow": "ellipsis",
                            },
                            style_header={
                                "backgroundColor": "var(--mantine-color-default)",
                                "color": "var(--mantine-color-text)",
                                "fontWeight": 600,
                            },
                            style_cell_conditional=[
                                {
                                    "if": {"column_id": "job"},
                                    "width": "64px",
                                    "minWidth": "64px",
                                    "maxWidth": "64px",
                                    "textAlign": "center",
                                },
                                {
                                    "if": {"column_id": "player_name"},
                                    "width": "180px",
                                    "minWidth": "180px",
                                    "maxWidth": "180px",
                                },
                            ],
                            style_data_conditional=[
                                {
                                    "if": {"column_id": "job"},
                                    "fontFamily": "job-icons",
                                    "fontSize": "1.4em",
                                },
                                {
                                    "if": {"state": "active"},
                                    "backgroundColor": "var(--mantine-color-blue-light)",
                                    "border": "1px solid var(--mantine-primary-color-filled)",
                                },
                                {
                                    "if": {"state": "selected"},
                                    "backgroundColor": "var(--mantine-color-blue-light)",
                                    "border": "1px solid var(--mantine-primary-color-filled)",
                                },
                            ],
                            css=[
                                {
                                    "selector": "table",
                                    "rule": "table-layout: fixed; width: 100%; min-width: 520px;",
                                },
                            ],
                        ),
                        dmc.Group(
                            dmc.Button("Fetch gearsets", id="party-fetch-gearsets")
                        ),
                        dmc.Alert(
                            id="party-build-warning",
                            title="Some gearsets could not be loaded",
                            color="yellow",
                            withCloseButton=True,
                            hide=True,
                            style={"whiteSpace": "pre-line"},
                        ),
                    ],
                    gap="md",
                ),
                dmc.Divider(),
                html.Fieldset(
                    id="party-job-builds",
                    children=dmc.Stack(
                        [
                            dmc.Group(
                                [
                                    dmc.Group(
                                        [
                                            dmc.Title("Job builds", order=3),
                                            job_stats_guidance("party-job-stats-info"),
                                        ],
                                        gap="xs",
                                        align="center",
                                    ),
                                    dmc.Button(
                                        "Expand all",
                                        id="party-toggle-builds",
                                        variant="light",
                                        size="xs",
                                    ),
                                ],
                                justify="space-between",
                                align="center",
                            ),
                            dcc.Store(id="party-rebuild-id", data=rebuild_id),
                            dcc.Store(id="party-request"),
                            dcc.Store(id="party-run"),
                            dmc.Box(
                                party_build_accordion(encounter, builds)
                                if encounter
                                else None,
                                id="party-build-accordion",
                            ),
                            dmc.Group(
                                [
                                    dmc.Button(
                                        "Analyze party",
                                        id="party-analyze-button",
                                        disabled=rebuild_id is not None,
                                    ),
                                    dmc.Text(
                                        id="party-build-readiness",
                                        c="dimmed",
                                        size="sm",
                                    ),
                                    dmc.Text(id="party-analysis-feedback", c="dimmed"),
                                ],
                                align="center",
                            ),
                            dmc.Stack(
                                [
                                    dmc.Title("Analyzing party members", order=5),
                                    dmc.Group(id="party-progress-jobs", gap="xs"),
                                    dmc.Progress(
                                        id="party-progress-bar",
                                        value=0,
                                        size="lg",
                                        attributes={
                                            "root": {
                                                "aria-label": "Party analysis progress"
                                            }
                                        },
                                    ),
                                    html.Div(
                                        dmc.Text(id="party-progress-status", size="sm"),
                                        role="status",
                                    ),
                                ],
                                id="party-progress",
                                gap="xs",
                                style={}
                                if rebuild_id is not None
                                else {"display": "none"},
                            ),
                        ],
                        gap="md",
                    ),
                    style={
                        "border": "none",
                        "padding": 0,
                        "margin": 0,
                        "minWidth": 0,
                    },
                ),
            ],
            gap="xl",
        ),
        id="party-quick-build-input",
        style={"display": "block" if encounter else "none"},
    )
