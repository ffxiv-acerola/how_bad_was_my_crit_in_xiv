"""Plot observed and theoretical action DPS distributions."""

from html import escape

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from crit_app_v2.figures.player_rotation import percentile_to_dps
from crit_app_v2.figures.style import (
    ACTUAL_COLOR,
    DISTRIBUTION_COLOR,
    DISTRIBUTION_FILL,
    style_player_figure,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    PlayerDpsDistribution,
    percentile_cdf,
)
from crit_app_v2.player_analysis.calculation.rotation_table import RotationTableResult


def make_action_percentile_df(
    rotation: RotationTableResult, distribution: PlayerDpsDistribution
) -> pd.DataFrame:
    """Calculate observed and theoretical action DPS percentiles.

    Parameters
    ----------
    rotation
        Rotation containing filtered observed action DPS.
    distribution
        Validated action distributions.

    Returns
    -------
    pd.DataFrame
        One row per action, ordered by median DPS and indexed from zero.

    Raises
    ------
    ValueError
        If no action distributions exist or an observed action is missing or
        ambiguously matched, ignoring case.
    """
    if not distribution.unique_actions_distribution:
        raise ValueError("No action distributions are available.")
    actions = rotation.action_dps
    names = actions["ability_name"].str.casefold()
    rows = []
    for (
        action_name,
        action_distribution,
    ) in distribution.unique_actions_distribution.items():
        matches = actions.loc[names == action_name.casefold(), "amount"]
        if len(matches) != 1:
            raise ValueError(f"Unable to match observed action {action_name!r}.")
        actual_dps = float(matches.iloc[0])
        support = action_distribution.support
        cumulative = percentile_cdf(action_distribution.dps_distribution, support)
        rows.append(
            {
                "action_name": action_name,
                "lowerfence": percentile_to_dps(support, cumulative, 0.1),
                "q1": percentile_to_dps(support, cumulative, 0.25),
                "median": percentile_to_dps(support, cumulative, 0.5),
                "q3": percentile_to_dps(support, cumulative, 0.75),
                "upperfence": percentile_to_dps(support, cumulative, 0.9),
                "99th_percentile": percentile_to_dps(support, cumulative, 0.99),
                "actual_dps": actual_dps,
                "actual_percentile": float(
                    cumulative[np.abs(support - actual_dps).argmin()]
                ),
            }
        )
    return pd.DataFrame(rows).sort_values("median").reset_index(drop=True)


def _action_row_height(n_actions: int) -> int:
    """Choose a per-action height for the box plot."""
    if n_actions <= 7:
        return 105
    if n_actions <= 10:
        return 85
    if n_actions <= 15:
        return 65
    if n_actions <= 20:
        return 55
    return 45


def make_action_box_and_whisker_figure(
    rotation: RotationTableResult, distribution: PlayerDpsDistribution
) -> go.Figure:
    """Plot action DPS distributions and filtered observed DPS.

    Parameters
    ----------
    rotation
        Saved rotation with filtered observed action DPS.
    distribution
        Validated, compact player and action distributions.

    Returns
    -------
    go.Figure
        Horizontal box plots and actual DPS markers with percentile hover text.

    Raises
    ------
    ValueError
        If action distributions cannot be matched to observed actions.
    """
    actions = make_action_percentile_df(rotation, distribution)
    positions = list(range(len(actions)))
    hover_labels = [
        f"<b>{escape(row['action_name'])}</b><br><br>"
        f"Actual DPS: {row['actual_dps']:,.0f} DPS<br>"
        f"Percentile: {row['actual_percentile']:.1%}<br><br>"
        f"10th %: {row['lowerfence']:,.0f} DPS<br>"
        f"25th %: {row['q1']:,.0f} DPS<br>"
        f"50th %: {row['median']:,.0f} DPS<br>"
        f"75th %: {row['q3']:,.0f} DPS<br>"
        f"90th %: {row['upperfence']:,.0f} DPS<br>"
        f"99th %: {row['99th_percentile']:,.0f} DPS"
        for row in actions.to_dict("records")
    ]
    figure = go.Figure()
    figure.add_trace(
        go.Box(
            orientation="h",
            y=positions,
            lowerfence=actions["lowerfence"],
            q1=actions["q1"],
            median=actions["median"],
            q3=actions["q3"],
            upperfence=actions["upperfence"],
            name="DPS Distribution",
            marker_color=DISTRIBUTION_COLOR,
            hoverinfo="skip",
            boxmean=True,
            boxpoints=False,
            line={"width": 2},
            fillcolor=DISTRIBUTION_FILL,
        )
    )
    figure.add_trace(
        go.Scatter(
            x=actions["actual_dps"],
            y=positions,
            mode="markers",
            name="Actual DPS",
            marker={"size": 9, "color": ACTUAL_COLOR, "symbol": "diamond"},
            hovertext=hover_labels,
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )
    figure.update_yaxes(
        labelalias=actions["action_name"].to_dict(),
        dtick=1,
        range=[-0.5, len(actions) - 0.5],
    )
    figure.update_xaxes(title_text="Damage per second (DPS)")
    figure.update_layout(
        title="DPS distributions by action",
        height=len(actions) * _action_row_height(len(actions)),
    )
    return style_player_figure(figure)
