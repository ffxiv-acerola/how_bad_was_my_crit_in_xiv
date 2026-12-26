"""Dash Mantine components for player and party job-stat forms."""

from __future__ import annotations

from typing import TYPE_CHECKING

import dash_mantine_components as dmc
from dash import dcc
from dash_iconify import DashIconify

from crit_app.game_data import (
    ROLE_SPECS,
    SPEED_STAT_SPEC,
    STAT_INPUTS,
    Role,
    StatInput,
    Stats,
)
from crit_app.ui.gearset_manager import gearset_manager

if TYPE_CHECKING:
    from crit_app.build_providers.models import RoleBuildStatsModel
    from crit_app.player_analysis.persistence.load import SavedJobBuild

ROLE_OPTIONS = [{"label": role.value, "value": role.value} for role in Role]


def job_stats_guidance(button_id: str) -> dmc.Tooltip:
    """Create the shared, accessible stat-entry guidance tooltip."""
    return dmc.Tooltip(
        dmc.ActionIcon(
            children=DashIconify(
                icon="tabler:info-circle", width=16, style={"display": "block"}
            ),
            id=button_id,
            buttonProps={"aria-label": "Job stat input guidance"},
            variant="subtle",
            color="gray",
            size=20,
        ),
        label=dmc.List(
            [
                dmc.ListItem(
                    "Do not include the party composition bonus in main stat."
                ),
                dmc.ListItem("Include any food stat bonuses."),
                dmc.ListItem("Include any potions."),
            ],
            size="sm",
            spacing="xs",
        ),
        withArrow=True,
        multiline=True,
        w=280,
    )


def stat_input(
    value: int | None,
    stat_input: StatInput,
    role: Role,
    input_id: str | dict[str, str | int],
    description: str | None = None,
    main_stat_label: str | None = None,
):
    """Create a labeled numeric input using the stat's allowed range.

    The role determines the main- and speed-stat labels unless the main-stat
    label is overridden; other fields use the stat name. The input renders its
    own label, description, and validation error.
    """
    if stat_input.stat_name is Stats.MAIN_STAT:
        label = main_stat_label or ROLE_SPECS[role].main_stat_label
    elif stat_input.stat_name is Stats.SPEED_STAT:
        label = SPEED_STAT_SPEC[ROLE_SPECS[role].speed_stat].display_name
    else:
        label = stat_input.stat_name.replace("_", " ").capitalize()

    return dmc.NumberInput(
        label=label,
        description=description,
        value=value,
        placeholder=stat_input.placeholder_text(),
        min=stat_input.lower,
        max=stat_input.upper,
        id=input_id,
        error=None,
        inputWrapperOrder=["label", "description", "error", "input"],
        withAsterisk=False,
        clampBehavior="none",
        allowDecimal=False,
        thousandSeparator=",",
    )


def _create_stat_grid(
    selected_role: Role, stats: RoleBuildStatsModel | None
) -> dmc.Stack:
    """Create a responsive grid of stat inputs for the selected role."""
    role_spec = ROLE_SPECS[selected_role]
    stat_input_span = {"base": 12, "sm": 6, "md": 4}

    stat_grid = dmc.Stack(
        [
            dmc.Group(
                [
                    dmc.Title("Job Stats", order=3),
                    job_stats_guidance("job-stats-info"),
                    dmc.Box(id="loaded-gearset-badge"),
                ],
                align="center",
                gap=2,
            ),
            dmc.Grid(
                [
                    dmc.GridCol(
                        stat_input(
                            value=stats.main_stat if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.MAIN_STAT],
                            role=selected_role,
                            input_id="main-stat-input",
                        ),
                        span=stat_input_span,
                    ),
                    dmc.GridCol(
                        stat_input(
                            value=stats.determination if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.DETERMINATION],
                            role=selected_role,
                            input_id="determination-stat-input",
                        ),
                        span=stat_input_span,
                    ),
                    dmc.GridCol(
                        stat_input(
                            value=stats.speed_stat if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.SPEED_STAT],
                            role=selected_role,
                            input_id="speed-stat-input",
                        ),
                        span=stat_input_span,
                    ),
                    dmc.GridCol(
                        stat_input(
                            value=stats.critical_hit if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.CRITICAL_HIT],
                            role=selected_role,
                            input_id="critical-hit-stat-input",
                        ),
                        span=stat_input_span,
                    ),
                    dmc.GridCol(
                        stat_input(
                            value=stats.direct_hit if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.DIRECT_HIT],
                            role=selected_role,
                            input_id="direct-hit-stat-input",
                        ),
                        span=stat_input_span,
                    ),
                    dmc.GridCol(
                        stat_input(
                            value=stats.weapon_damage if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.WEAPON_DAMAGE],
                            role=selected_role,
                            input_id="weapon-damage-stat-input",
                        ),
                        span=stat_input_span,
                    ),
                    dmc.GridCol(
                        stat_input(
                            value=stats.tenacity if stats is not None else None,
                            stat_input=STAT_INPUTS[Stats.TENACITY],
                            role=selected_role,
                            input_id="tenacity-stat-input",
                        ),
                        id="bottom-build-row",
                        span=stat_input_span,
                        style={
                            "display": "block"
                            if role_spec.requires_tenacity
                            else "none"
                        },
                    ),
                ],
                gap="md",
            ),
        ],
        gap="sm",
    )

    return stat_grid


def player_analysis_job_build(
    saved_build: SavedJobBuild | None = None,
    *,
    saved_analysis_id: str | None = None,
) -> dmc.Paper:
    """Create a blank or saved player job-stats form."""
    role_build = saved_build.role_build if saved_build is not None else None
    selected_role = role_build.role if role_build is not None else Role.HEALER
    stats = role_build.stats if role_build is not None else None

    return dmc.Paper(
        [
            dmc.Stack(
                [
                    dmc.Title("Player Analysis", order=1),
                    dmc.Text("Analyze damage variability for a single player."),
                    dmc.Divider(),
                    dmc.Title("Select a Role and Enter Gearset", order=3),
                    dmc.Text(
                        "A gearset must be fully entered before a log can be "
                        "analyzed. You can load a build from an etro.gg / "
                        "xivgear.app URL, or manually enter the values.",
                        c="dimmed",
                    ),
                    dmc.Grid(
                        [
                            dmc.GridCol(
                                dmc.TextInput(
                                    id="gearset-url",
                                    label="Gearset URL",
                                    value=saved_build.job_build_url
                                    if saved_build is not None
                                    else None,
                                    placeholder="Enter etro.gg / xivgear.app build URL",
                                    error=None,
                                ),
                                span={"base": 12, "md": 9},
                            ),
                            dmc.GridCol(
                                dmc.Button(
                                    "Submit",
                                    id="gearset-url-button",
                                    fullWidth=True,
                                ),
                                span={"base": 12, "md": 3},
                                style={"display": "flex", "alignItems": "flex-end"},
                            ),
                        ],
                        gap="md",
                    ),
                    dmc.Select(
                        id="xiv-gear-select",
                        label="Select build",
                        data=[],
                        placeholder="Choose a gearset from this sheet",
                        style={"display": "none"},
                        value=None,
                        allowDeselect=False,
                    ),
                    dmc.Select(
                        id="role-select",
                        label="Role",
                        data=ROLE_OPTIONS,
                        value=selected_role.value,
                        allowDeselect=False,
                        w={"base": "100%", "md": "50%"},
                    ),
                    dcc.Store(id="loaded-job-build"),
                    dcc.Store(id="saved-analysis-id", data=saved_analysis_id),
                    _create_stat_grid(selected_role, stats),
                    gearset_manager(apply_default=saved_build is None),
                ],
                gap="md",
            )
        ],
        withBorder=True,
        shadow="sm",
        radius="md",
        p="xl",
    )
