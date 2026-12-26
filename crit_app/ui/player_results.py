"""Mantine presentation adapters for player-analysis results."""

import logging

import dash_mantine_components as dmc
from dash import dcc
from dash_iconify import DashIconify

from crit_app.figures.player_actions import make_action_box_and_whisker_figure
from crit_app.figures.player_rotation import (
    make_rotation_pdf_figure,
    percentile_to_dps,
)
from crit_app.figures.style import ACTUAL_COLOR
from crit_app.player_analysis.calculation.dps_distribution import (
    PlayerDpsDistribution,
    observed_rotation_result,
    percentile_cdf,
)
from crit_app.player_analysis.persistence.load import SavedPlayerAnalysis
from crit_app.ui.fflogs_encounter import fflogs_encounter_card
from crit_app.ui.job_stats import player_analysis_job_build

logger = logging.getLogger(__name__)


def rotation_percentile_text(percentile: float) -> str:
    """Choose the result message for a percentile expressed as a fraction.

    Raises
    ------
    ValueError
        If the percentile is not between zero and one.
    """
    if not 0 <= percentile <= 1:
        raise ValueError("Result percentile must be between zero and one.")
    for upper_bound, message in (
        (0.2, "On second thought, let's pretend this run never happened..."),
        (0.4, "BADBADNOTGOOD."),
        (0.65, "Mid."),
        (0.85, "Actually pretty good."),
        (0.95, "Really good."),
        (0.99, "Incredibly good."),
    ):
        if percentile <= upper_bound:
            return message
    return "Personally blessed by Yoshi-P himself."


def saved_rotation_result(saved: SavedPlayerAnalysis) -> tuple[float, float] | None:
    """Return a saved rotation's DPS and percentile, or ``None`` on error."""
    try:
        return observed_rotation_result(saved.rotation, saved.distribution)
    except (AttributeError, KeyError, TypeError, ValueError):
        logger.exception("Unable to calculate saved rotation result")
        return None


def _rotation_results(saved: SavedPlayerAnalysis):
    """Render the saved rotation plot and percentile table or a safe error."""
    try:
        distribution = saved.distribution
        dps, percentile = observed_rotation_result(saved.rotation, distribution)
        return dmc.Stack(
            [
                dcc.Graph(
                    id="rotation-dps-graph",
                    figure=make_rotation_pdf_figure(distribution, dps),
                    config={"displaylogo": False},
                ),
                dmc.Text(
                    "Note: the DPS displayed here might not exactly match the FFLogs damage done table because of differences in how FFLogs reports the elapsed times and downtime. This does not affect the crit RNG analysis. "
                ),
                make_rotation_percentile_table(distribution, dps, percentile),
            ]
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        logger.exception("Unable to render saved rotation results")
        return dmc.Alert(
            "Unable to display rotation results for this analysis.",
            id="rotation-results-error",
            color="red",
        )


def _action_results(saved: SavedPlayerAnalysis):
    """Render the saved action plot or a safe error."""
    try:
        return dmc.Stack(
            [
                dcc.Graph(
                    id="action-dps-graph",
                    figure=make_action_box_and_whisker_figure(
                        saved.rotation, saved.distribution
                    ),
                    config={"displaylogo": False},
                ),
                dmc.Text(
                    "Note: reported DoT DPS values from FFLogs might be underestimated "
                    "compared to the computed DPS distributions. This is a known issue with "
                    "currently no fix because of how DoT damage information is conveyed via ACT."
                ),
            ]
        )

    except (AttributeError, KeyError, TypeError, ValueError):
        logger.exception("Unable to render saved action results")
        return dmc.Alert(
            "Unable to display action results for this analysis.",
            id="action-results-error",
            color="red",
        )


def player_result_tabs(saved: SavedPlayerAnalysis) -> dmc.Tabs:
    """Render the saved rotation and action result tabs."""
    return dmc.Tabs(
        [
            dmc.TabsList(
                [
                    dmc.TabsTab("Rotation", value="rotation"),
                    dmc.TabsTab("Actions", value="actions"),
                ]
            ),
            dmc.TabsPanel(_rotation_results(saved), value="rotation", pt="md"),
            dmc.TabsPanel(_action_results(saved), value="actions", pt="md"),
        ],
        id="player-results-tabs",
        value="rotation",
        keepMounted=False,
        style={"minHeight": "100vh"},
    )


def _interpretation_details(
    percentile: float, actual_dps: float, distribution: PlayerDpsDistribution
) -> list[dmc.Text]:
    """Describe the result and compare it with a distribution percentile."""
    if percentile < 0.25:
        interpretation = (
            "If you repeated this fight with the same rotation and kill time but "
            + "different damage RNG, your DPS would likely be higher."
        )
    elif percentile < 0.4:
        interpretation = (
            "If you repeated this fight with the same rotation and kill time but "
            + "different damage RNG, your DPS would be slightly more likely to be higher."
        )
    elif percentile <= 0.6:
        interpretation = (
            "Your result is near the middle of the possible outcomes for this "
            + "rotation. A repeat with different damage RNG could be higher or lower."
        )
    elif percentile <= 0.75:
        interpretation = (
            "If you repeated this fight with the same rotation and kill time but "
            + "different damage RNG, your DPS would be slightly more likely to be lower."
        )
    else:
        interpretation = (
            "If you repeated this fight with the same rotation and kill time but "
            + "different damage RNG, your DPS would likely be lower."
        )

    reference = 0.95 if percentile < 0.9 else 0.5
    support = distribution.rotation_dps_support
    cumulative = percentile_cdf(distribution.rotation_dps_distribution, support)
    reference_dps = percentile_to_dps(support, cumulative, reference)
    difference = reference_dps - actual_dps
    if abs(difference) < 0.5:
        comparison = "about the same DPS as"
    else:
        direction = "higher" if difference > 0 else "lower"
        comparison = f"about {abs(difference):,.0f} DPS {direction} than"
    reference_label = (
        "A good crit RNG run (95th percentile)"
        if reference == 0.95
        else "A typical crit RNG run (50th percentile)"
    )
    return [
        dmc.Text(interpretation),
        dmc.Text(
            f"{reference_label} would have {comparison} this run, "
            + "assuming the same rotation and fight conditions."
            + (
                " You would deal at least that much DPS in roughly 1 in 20 runs."
                if reference == 0.95
                else ""
            )
        ),
        dmc.Text(
            "This analysis only measures damage RNG; it does not "
            + "tell you whether your rotation was good. A site like xivanalysis "
            + "is better suited to evaluating your rotation. For an "
            + "extreme example, a White Mage who only used Afflatus "
            + "Misery and got a critical direct hit with a high damage "
            + "roll could have amazing RNG but a bad rotation. In "
            + "practice, rotation consistency and kill time (such as "
            + "ending on a burst window) usually have a much larger "
            + "impact on DPS than damage RNG.",
            size="sm",
        ),
    ]


def _raw_dps_explanation() -> dmc.Stack:
    """Explain how raw DPS differs from FFLogs rDPS/aDPS percentiles."""
    return dmc.Stack(
        [
            dmc.Text(
                [
                    "This crit RNG percentile describes the damage distribution for "
                    "this rotation, kill time, party composition, and build. "
                    "FFLogs percentiles compare kills with different rotations, "
                    "gear, party compositions, and kill times, and use derived "
                    "metrics such as ",
                    dmc.Anchor(
                        "rDPS and aDPS",
                        href="https://www.fflogs.com/help/rdps",
                        target="_blank",
                    ),
                    ".",
                ],
                size="sm",
            ),
            dmc.Text(
                "Raw DPS is affected by party composition and external buffs. "
                "For jobs such as Scholar and Astrologian, contributions to "
                "their buffs can make rDPS differ substantially from raw DPS "
                "and are not captured here. For jobs such as White Mage and "
                "Sage, raw DPS can indicate how well the player used raid buffs.",
                size="sm",
            ),
        ],
        gap="xs",
    )


def _raw_dps_notice(open_id: dict[str, str]) -> dmc.Alert:
    """Render the always-visible raw DPS caveat with a link to details."""
    return dmc.Alert(
        dmc.Group(
            [
                dmc.Text(
                    "This analysis is for raw DPS, not rDPS or aDPS. Its crit RNG "
                    "percentile is not an FFLogs percentile.",
                    size="sm",
                ),
                dmc.Button(
                    "More information",
                    id=open_id,
                    variant="subtle",
                    size="compact-xs",
                ),
            ],
            gap="xs",
        ),
        id="raw-dps-notice",
        icon=DashIconify(icon="tabler:info-circle", width=18),
        color="blue",
        variant="light",
        py="xs",
    )


def _raw_dps_modal(modal_id: dict[str, str]) -> dmc.Modal:
    """Render the raw DPS explanation modal."""
    return dmc.Modal(
        _raw_dps_explanation(),
        id=modal_id,
        title="Understanding raw DPS and percentiles",
        size="lg",
        opened=False,
        closeButtonProps={"children": dmc.VisuallyHidden("Close result explanation")},
    )


def _result_interpretation(details: list[dmc.Text]) -> dmc.Accordion:
    """Render the interpretation details in a closed accordion."""
    return dmc.Accordion(
        dmc.AccordionItem(
            [
                dmc.AccordionControl("How to interpret this result"),
                dmc.AccordionPanel(dmc.Stack(details)),
            ],
            value="interpretation",
        ),
        id="result-interpretation-accordion",
        variant="separated",
    )


def _result_actions(analysis_id: str, xivanalysis_url: str) -> dmc.Group:
    """Render the copy-link button and xivanalysis link."""
    return dmc.Group(
        [
            dmc.CopyButton(
                [DashIconify(icon="tabler:copy", width=16), "Copy analysis link"],
                id={"type": "analysis-copy", "analysis_id": analysis_id},
                value="",
                disabled=True,
                copiedChildren=[DashIconify(icon="tabler:check", width=16), "Copied"],
                buttonProps={
                    "aria-label": "Copy analysis link",
                    "variant": "default",
                    "size": "xs",
                },
            ),
            dmc.Anchor(
                dmc.Group(
                    [
                        DashIconify(icon="tabler:external-link", width=16),
                        "xivanalysis",
                    ],
                    gap=6,
                ),
                id="xivanalysis-link",
                href=xivanalysis_url,
                target="_blank",
                size="sm",
            ),
        ],
        gap="md",
    )


def player_result_summary(
    player_name: str,
    percentile: float | None,
    actual_dps: float | None,
    distribution: PlayerDpsDistribution | None,
    analysis_id: str,
    xivanalysis_url: str,
) -> dmc.Stack:
    """Render the result header, caveat, explanations, and share actions."""
    modal_id = {"type": "result-interpretation-modal", "analysis_id": analysis_id}
    open_id = {"type": "result-interpretation-open", "analysis_id": analysis_id}
    if percentile is None:
        result_text = dmc.Alert(
            "Unable to display the result percentile for this analysis.", color="red"
        )
        details = []
        breakdown_text = None
    else:
        if actual_dps is None or distribution is None:
            raise ValueError("A result percentile requires DPS and a distribution.")
        displayed_percentile = f"{percentile:.1%}"
        result_text = dmc.Stack(
            [
                dmc.Text(
                    f"{rotation_percentile_text(percentile)} Your DPS corresponded to "
                    + f"the {displayed_percentile} percentile of the theoretical DPS distribution."
                ),
                *(
                    [
                        dmc.Text(
                            "If this result looks surprising, double-check your gearset stats. "
                            + "Extreme percentiles can also be rounded.",
                        )
                    ]
                    if displayed_percentile in ("0.0%", "100.0%")
                    else []
                ),
            ],
            gap="xs",
        )
        details = _interpretation_details(percentile, actual_dps, distribution)
        breakdown_text = dmc.Stack(
            [
                dmc.Title("Crit RNG Analysis Breakdown", order=2),
                dmc.Text(
                    "The tabs below show how your DPS compares against the theoretical DPS distribution for your rotation and for each action."
                ),
            ]
        )
    return dmc.Stack(
        [
            dmc.Group(
                [
                    dmc.Title(f"{player_name}, your crit was...", order=2),
                    _result_actions(analysis_id, xivanalysis_url),
                ],
                justify="space-between",
                align="center",
            ),
            result_text,
            _raw_dps_notice(open_id),
            _raw_dps_modal(modal_id),
            *([_result_interpretation(details)] if details else []),
            *([breakdown_text] if breakdown_text is not None else []),
        ]
    )


def make_rotation_percentile_table(
    distribution: PlayerDpsDistribution, actual_dps: float, actual_percentile: float
) -> dmc.Table:
    """Render formatted rotation percentiles and highlight the observed result."""
    support = distribution.rotation_dps_support
    cumulative = percentile_cdf(distribution.rotation_dps_distribution, support)
    rows = [
        (percentile, percentile_to_dps(support, cumulative, percentile), False)
        for percentile in (0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 0.999)
    ]
    rows.append((actual_percentile, actual_dps, True))
    records = []
    for percentile, dps, actual in sorted(rows, key=lambda row: row[0]):
        cells = [
            dmc.TableTd(f"{dps:,.0f}"),
            dmc.TableTd(f"{percentile:.1%}"),
        ]
        if actual:
            records.append(dmc.TableTr(cells, bg=ACTUAL_COLOR, c="#111111", fw=700))
        else:
            records.append(dmc.TableTr(cells))
    return dmc.Table(
        [
            dmc.TableThead(
                dmc.TableTr([dmc.TableTh("DPS"), dmc.TableTh("Percentile")])
            ),
            dmc.TableTbody(records),
            dmc.TableCaption(
                "Various DPS values and their associated percentiles. Actual DPS and percentile is highlighed in red."
            ),
        ]
    )


def saved_player_results(
    saved: SavedPlayerAnalysis, *, analysis_id: str
) -> dmc.Container:
    """Render the saved build, encounter, and player results together."""
    encounter_selection = saved.encounter_selection
    encounter = encounter_selection.encounter
    player = encounter_selection.player
    rotation_result = saved_rotation_result(saved)
    return dmc.Container(
        dmc.Stack(
            [
                player_analysis_job_build(
                    saved.job_build, saved_analysis_id=analysis_id
                ),
                fflogs_encounter_card(saved.encounter_selection),
                dmc.Paper(
                    dmc.Stack(
                        [
                            player_result_summary(
                                player_name=player.player_name,
                                percentile=(
                                    rotation_result[1]
                                    if rotation_result is not None
                                    else None
                                ),
                                actual_dps=(
                                    rotation_result[0]
                                    if rotation_result is not None
                                    else None
                                ),
                                distribution=(
                                    saved.distribution
                                    if rotation_result is not None
                                    else None
                                ),
                                analysis_id=analysis_id,
                                xivanalysis_url=(
                                    f"https://xivanalysis.com/fflogs/"
                                    f"{encounter.encounter_url.report_id}/"
                                    f"{encounter.fight_id_resolved}/{player.player_id}"
                                ),
                            ),
                            player_result_tabs(saved),
                        ]
                    ),
                    withBorder=True,
                    shadow="sm",
                    radius="md",
                    p="xl",
                ),
            ]
        ),
        size="xl",
        py="xl",
    )


def player_analysis_not_found() -> dmc.Container:
    """Show a missing analysis link with a way back home."""
    return dmc.Container(
        dmc.Stack(
            [
                dmc.Title("404 Not Found"),
                dmc.Text("This analysis link does not exist."),
                dmc.Anchor("Return home", href="/"),
            ]
        ),
        size="xl",
        py="xl",
    )


def player_analysis_unavailable(message: str) -> dmc.Container:
    """Display a safe error message for an unavailable analysis."""
    return dmc.Container(
        dmc.Alert(
            message,
            color="red",
            title="Analysis unavailable",
        ),
        size="xl",
        py="xl",
    )
