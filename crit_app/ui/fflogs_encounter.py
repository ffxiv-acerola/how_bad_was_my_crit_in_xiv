"""Dash Mantine components for FFLogs encounter selection."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import dash_mantine_components as dmc
from dash import dcc
from dash_iconify import DashIconify

from crit_app.fflogs_encounters.models import Encounter, EncounterPlayer
from crit_app.game_data import JOB_SPECS, Role, Stats
from crit_app.game_data.encounters import get_phase_options
from crit_app.ui.party_builds import quick_build_input

if TYPE_CHECKING:
    from crit_app.player_analysis.persistence.load import SavedEncounterSelection

_HIDDEN = {"display": "none"}
_VISIBLE = {"display": "block"}


def format_kill_time(kill_time: float) -> str:
    """Format a fight duration in seconds as ``mm:ss.mmm``.

    Raises
    ------
    ValueError
        If the duration is negative.
    """
    if kill_time < 0:
        raise ValueError("Kill time cannot be negative")
    total_ms = round(kill_time * 1000)
    minutes, remainder = divmod(total_ms, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def encounter_title(encounter: Encounter) -> str:
    """Return the encounter name with its formatted duration."""
    return f"{encounter.encounter_name} ({format_kill_time(encounter.kill_time)})"


def unsupported_encounter_message(encounter: Encounter) -> str:
    """Return feedback for an encounter that cannot be analyzed."""
    return f"Sorry, {encounter.encounter_name} is not a supported encounter."


def encounter_to_store(encounter: Encounter) -> dict[str, Any]:
    """Serialize an encounter for a ``dcc.Store``."""
    return encounter.model_dump(mode="json")


def phase_select_state(
    encounter: Encounter,
) -> tuple[list[dict[str, str]], str, dict[str, str]]:
    """Return phase select data, its reset value, and its visibility style."""
    options = get_phase_options(encounter.encounter_id, encounter.last_phase_index)
    data = [{"value": str(option.value), "label": option.label} for option in options]
    return data, "0", _VISIBLE if len(options) > 1 else _HIDDEN


def _player_label(player: EncounterPlayer) -> dmc.Group:
    """Display a player's job icon and name."""
    glyph = JOB_SPECS[player.job].icon_glyph
    return dmc.Group(
        [
            dmc.Text(
                glyph,
                span=True,
                size="xl",
                style={"fontFamily": "job-icons", "lineHeight": 1},
            ),
            dmc.Text(player.player_name, span=True),
        ],
        gap="xs",
    )


def _player_radio(player: EncounterPlayer, selected_role: Role) -> dmc.Radio:
    """Create a radio for a player, disabled outside the selected role."""
    return dmc.Radio(
        label=_player_label(player),
        value=str(player.player_id),
        disabled=player.role is not selected_role,
        # Mantine top-aligns the radio with its label, so the tall icon glyph
        # would otherwise sit below the radio.
        styles={"body": {"alignItems": "center"}},
    )


def party_fflogs_encounter_card(
    encounter: Encounter | None = None,
    builds: Mapping[int, Mapping[Stats, int]] | None = None,
    *,
    phase_id: int = 0,
    rebuild_id: str | None = None,
    completed: bool = False,
) -> dmc.Paper:
    """Create the party analysis introduction, encounter form, and build sections.

    Parameters
    ----------
    encounter
        Optional trusted encounter to prefill.
    builds
        Optional saved player stats keyed by player ID and stat.
    phase_id
        Previously selected phase, or zero for the entire fight.
    rebuild_id
        Saved party ID when its results need rebuilding.
    completed
        Whether current results are available and inputs should start collapsed.

    Returns
    -------
    dmc.Paper
        Party encounter and build-entry form.
    """
    phase_data, phase_value, phase_style = (
        phase_select_state(encounter)
        if encounter is not None
        else ([{"value": "0", "label": "Entire Fight"}], "0", _HIDDEN)
    )
    summary = None
    if encounter is not None and (completed or rebuild_id is not None):
        phase_label = next(
            option["label"] for option in phase_data if option["value"] == str(phase_id)
        )
        summary = f"{encounter_title(encounter)} · {phase_label}"
    form = dmc.Stack(
        [
            dmc.Text(
                "Analyze damage variability for the whole party and the "
                "likelihood of faster kill times."
            ),
            dmc.Divider(),
            dmc.Stack(
                [
                    dmc.Title("Encounter", order=3),
                    dmc.Grid(
                        [
                            dmc.GridCol(
                                dmc.TextInput(
                                    id="party-fflogs-url",
                                    label="Log URL",
                                    value=str(encounter.encounter_url.build_url)
                                    if encounter
                                    else "",
                                    placeholder="https://www.fflogs.com/reports/...",
                                ),
                                span={"base": 12, "md": 9},
                            ),
                            dmc.GridCol(
                                dmc.Button(
                                    "Submit",
                                    id="party-fflogs-url-button",
                                    fullWidth=True,
                                ),
                                span={"base": 12, "md": 3},
                                style={"display": "flex", "alignItems": "flex-end"},
                            ),
                        ],
                        gap="md",
                    ),
                    dmc.Title(
                        encounter_title(encounter) if encounter else None,
                        id="party-encounter-name-time",
                        order=4,
                    ),
                    dmc.Select(
                        id="party-phase-select",
                        label="Phase",
                        data=phase_data,
                        value=str(phase_id) if encounter is not None else phase_value,
                        allowDeselect=False,
                        w={"base": "100%", "md": "50%"},
                        style=phase_style,
                    ),
                ],
                gap="md",
            ),
            quick_build_input(encounter, builds, rebuild_id=rebuild_id),
        ],
        gap="xl",
    )
    return dmc.Paper(
        dmc.Stack(
            [
                dcc.Store(
                    id="party-loaded-encounter",
                    data=encounter_to_store(encounter) if encounter else None,
                ),
                dmc.Title("Party Analysis", order=1),
                dmc.Accordion(
                    dmc.AccordionItem(
                        [
                            dmc.AccordionControl(
                                dmc.Group(
                                    [
                                        dmc.Text("Edit analysis inputs", fw=500),
                                        dmc.Text(
                                            summary,
                                            fw=700,
                                            c="var(--mantine-color-text)",
                                            size="sm",
                                        )
                                        if summary is not None
                                        else None,
                                    ],
                                    justify="space-between",
                                ),
                                style=_HIDDEN if summary is None else {},
                            ),
                            dmc.AccordionPanel(form),
                        ],
                        value="inputs",
                    ),
                    id="party-inputs",
                    value=None if completed else "inputs",
                    disableCollapse=rebuild_id is not None,
                    keepMountedMode="display-none",
                    variant="contained",
                    styles={
                        "item": {"border": 0},
                        "content": {"padding": "var(--mantine-spacing-md)"},
                    }
                    if summary is None
                    else {},
                ),
            ],
            gap="sm",
        ),
        withBorder=True,
        shadow="sm",
        radius="md",
        p="xl",
    )


def job_selection(
    encounter: Encounter | None,
    selected_role: Role,
    selected_player_id: str | None = None,
) -> dmc.RadioGroup:
    """Create the player selector, grouped by role.

    Only players in ``selected_role`` can be chosen. A selection outside that
    role is cleared.
    """
    sections: list[Any] = []
    value = None
    if encounter is not None:
        for role, players in encounter.players_by_role().items():
            if not players:
                continue
            sections.append(
                dmc.Stack(
                    [
                        dmc.Text(f"{role.value}s", fw=600, size="sm"),
                        *[_player_radio(player, selected_role) for player in players],
                    ],
                    gap="xs",
                )
            )
            if any(
                str(player.player_id) == selected_player_id and role is selected_role
                for player in players
            ):
                value = selected_player_id

    return dmc.RadioGroup(
        dmc.Stack(sections, gap="md"),
        id="player-select",
        value=value,
    )


def fflogs_encounter_card(
    saved_selection: SavedEncounterSelection | None = None,
) -> dmc.Paper:
    """Create the FFLogs card, optionally restoring a saved player selection."""
    encounter = saved_selection.encounter if saved_selection is not None else None
    phase_id = saved_selection.phase_id if saved_selection is not None else 0
    player = saved_selection.player if saved_selection is not None else None
    selected_role = player.role if player is not None else Role.HEALER
    selected_player_id = str(player.player_id) if player is not None else None
    phase_data, _, phase_style = (
        phase_select_state(encounter)
        if encounter is not None
        else ([{"value": "0", "label": "Entire Fight"}], "0", _HIDDEN)
    )
    return dmc.Paper(
        [
            dcc.Store(
                id="loaded-encounter",
                data=encounter_to_store(encounter) if encounter is not None else None,
            ),
            dmc.Stack(
                [
                    dmc.Title("Enter Log to Analyze", order=2),
                    dmc.Grid(
                        [
                            dmc.GridCol(
                                dmc.TextInput(
                                    id="fflogs-url",
                                    label="Log URL",
                                    value=str(encounter.encounter_url.build_url)
                                    if encounter is not None
                                    else "",
                                    placeholder="https://www.fflogs.com/reports/...",
                                ),
                                span={"base": 12, "md": 9},
                            ),
                            dmc.GridCol(
                                dmc.Button(
                                    "Submit",
                                    id="fflogs-url-button",
                                    fullWidth=True,
                                    disabled=True,
                                ),
                                span={"base": 12, "md": 3},
                                style={"display": "flex", "alignItems": "flex-end"},
                            ),
                        ],
                        gap="md",
                    ),
                    dmc.Title(
                        encounter_title(encounter) if encounter is not None else "",
                        id="encounter-name-time",
                        order=3,
                    ),
                    dmc.Select(
                        id="phase-select",
                        label="Phase",
                        data=phase_data,
                        allowDeselect=False,
                        value=str(phase_id),
                        w={"base": "100%", "md": "50%"},
                        style=phase_style,
                    ),
                    dmc.Group(
                        [
                            dmc.Title("Select a Job", order=4),
                            dmc.Tooltip(
                                dmc.ActionIcon(
                                    children=DashIconify(
                                        icon="tabler:info-circle",
                                        width=16,
                                        style={"display": "block"},
                                    ),
                                    id="job-select-info",
                                    buttonProps={
                                        "aria-label": "Job selection guidance"
                                    },
                                    variant="subtle",
                                    color="gray",
                                    size=20,
                                ),
                                label="Use the role selector to analyze jobs in another role.",
                                withArrow=True,
                                multiline=True,
                                w=280,
                            ),
                        ],
                        align="center",
                        gap=2,
                    ),
                    dmc.Box(
                        job_selection(encounter, selected_role, selected_player_id),
                        id="job-selection",
                    ),
                    dmc.Group(
                        [
                            dmc.Button("Analyze rotation", id="player-analyze-button"),
                            dmc.Text(id="player-analysis-feedback", c="red"),
                        ],
                        align="center",
                    ),
                ]
            ),
        ],
        withBorder=True,
        shadow="sm",
        radius="md",
        p="xl",
    )
