"""Mantine presentation adapters for player-analysis results."""

import logging

import dash_mantine_components as dmc
from dash import dcc

from crit_app_v2.analysis.dps_distribution import (
    PlayerDpsDistribution,
    get_dps_percentile,
    percentile_cdf,
)
from crit_app_v2.analysis.rotation_table import RotationTableResult
from crit_app_v2.analysis.saved_player_analysis import SavedPlayerAnalysis
from crit_app_v2.figures.player_actions import make_action_box_and_whisker_figure
from crit_app_v2.figures.player_rotation import (
    make_rotation_pdf_figure,
    percentile_to_dps,
)
from crit_app_v2.figures.style import ACTUAL_COLOR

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


def observed_rotation_result(
    rotation: RotationTableResult, distribution: PlayerDpsDistribution
) -> tuple[float, float]:
    """Return filtered observed DPS and its percentile as a fraction."""
    dps = float(rotation.action_dps["amount"].sum())
    percentile = get_dps_percentile(
        dps, distribution.rotation_dps_distribution, distribution.rotation_dps_support
    )
    return dps, percentile / 100


def saved_rotation_percentile(saved: SavedPlayerAnalysis) -> float | None:
    """Return a saved rotation's percentile, or ``None`` if it cannot be computed."""
    try:
        return observed_rotation_result(saved.rotation, saved.distribution)[1]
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


def player_result_summary(
    player_name: str,
    percentile: float | None,
    analysis_id: str,
    xivanalysis_url: str,
) -> dmc.Stack:
    """Render the result text, explanation modal, and share links."""
    modal_id = {"type": "result-interpretation-modal", "analysis_id": analysis_id}
    open_id = {"type": "result-interpretation-open", "analysis_id": analysis_id}
    share_id = {"type": "analysis-share-link", "analysis_id": analysis_id}
    copy_id = {"type": "analysis-copy", "analysis_id": analysis_id}
    if percentile is None:
        result_text = dmc.Alert(
            "Unable to display the result percentile for this analysis.", color="red"
        )
        breakdown_text = None
    else:
        result_text = dmc.Stack(
            [
                dmc.Text(
                    f"{rotation_percentile_text(percentile)} Your DPS corresponded to "
                    + f"the {percentile:.1%} percentile of the theoretical DPS distribution."
                ),
                dmc.Blockquote(
                    "This analysis is for raw DPS, not rDPS, aDPS, etc. The crit RNG percentile here "
                    + "is also different from any percntile from FFLogs.",
                    py="xs",
                    my=0,
                ),
            ],
            gap="xs",
        )
        breakdown_text = dmc.Stack(
            [
                dmc.Title("Crit RNG analysis breakdown", order=2),
                dmc.Text(
                    "The tabs below shows how your DPS compares against the theoretical DPS distribution for your rotation and for each action."
                ),
            ]
        )
    return dmc.Stack(
        [
            dmc.Title(f"{player_name}, your crit was...", order=2),
            result_text,
            dmc.Button(
                "What does this result mean?",
                id=open_id,
                variant="subtle",
                w="fit-content",
            ),
            dmc.Modal(
                dmc.Stack(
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
                            ]
                        ),
                        dmc.Text(
                            "Raw DPS is affected by party composition and external buffs. "
                            "For jobs such as Scholar and Astrologian, contributions to "
                            "their buffs can make rDPS differ substantially from raw DPS "
                            "and are not captured here. For jobs such as White Mage and "
                            "Sage, raw DPS can indicate how well the player used raid buffs."
                        ),
                    ]
                ),
                id=modal_id,
                title="Understanding raw DPS and percentiles",
                size="lg",
                opened=False,
                closeButtonProps={
                    "children": dmc.VisuallyHidden("Close result explanation")
                },
            ),
            dmc.Group(
                [
                    dmc.TextInput(
                        id=share_id,
                        label="Copy analysis link",
                        value="",
                        readOnly=True,
                        placeholder="Analysis link unavailable",
                        flex=1,
                        miw=220,
                    ),
                    dmc.CopyButton(
                        "Copy",
                        id=copy_id,
                        value="",
                        disabled=True,
                        copiedChildren="Copied",
                    ),
                ],
                align="end",
            ),
            dmc.Anchor(
                "Analyze rotation in xivanalysis",
                id="xivanalysis-link",
                href=xivanalysis_url,
                target="_blank",
            ),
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
