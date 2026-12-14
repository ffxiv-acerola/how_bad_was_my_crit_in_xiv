"""Plot the player's rotation DPS distribution."""

import numpy as np
import plotly.graph_objects as go

from crit_app_v2.figures.style import (
    ACTUAL_COLOR,
    DISTRIBUTION_COLOR,
    style_player_figure,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    FloatArray,
    PlayerDpsDistribution,
    get_dps_percentile,
    percentile_cdf,
)


def percentile_to_dps(
    support: FloatArray, cumulative: FloatArray, percentile: float
) -> float:
    """Return the DPS value nearest the requested cumulative percentile."""
    return float(support[np.abs(cumulative - percentile).argmin()])


def make_rotation_pdf_figure(
    distribution: PlayerDpsDistribution, actual_dps: float
) -> go.Figure:
    """Plot rotation DPS density and the observed DPS on the active-time basis.

    Parameters
    ----------
    distribution
        Validated, compact distribution for the saved player analysis.
    actual_dps
        Observed rotation DPS, normalized by active DPS time.

    Returns
    -------
    go.Figure
        Distribution plot with actual DPS and percentile hover information.
    """
    support = distribution.rotation_dps_support
    density = distribution.rotation_dps_distribution
    cumulative = percentile_cdf(density, support)
    actual_index = int(np.abs(support - actual_dps).argmin())
    visible_support = support[density > density.max() * 1e-4]
    title = (
        f"Rotation DPS distribution: μ = {distribution.rotation_mean:.0f} DPS, "
        f"σ = {distribution.rotation_std:.0f} DPS, γ = {distribution.rotation_skewness:.3f}"
    )
    figure = go.Figure()
    figure.add_scatter(
        x=support,
        y=density,
        name="DPS distribution",
        marker={"color": DISTRIBUTION_COLOR},
        hovertext=[f"Percentile: {value:.1%}" for value in cumulative],
        line={"width": 3},
    )
    figure.add_scatter(
        x=[actual_dps],
        y=[density[actual_index]],
        mode="markers",
        name="Actual DPS",
        marker={"size": 14, "color": ACTUAL_COLOR},
        hovertext=f"Percentile = {get_dps_percentile(actual_dps, density, support) / 100:.1%}",
    )
    figure.update_layout(
        title=title,
        xaxis_title="Damage per second (DPS)",
        yaxis_title="Frequency",
        height=500,
        margin={"l": 50, "r": 40, "t": 80, "b": 40},
    )
    lower = min(float(visible_support[0]), actual_dps)
    upper = max(float(visible_support[-1]), actual_dps)
    if lower == upper:
        lower, upper = float(support[0]), float(support[-1])
    padding = (upper - lower) * 0.02
    figure.update_xaxes(range=[lower - padding, upper + padding])
    return style_player_figure(figure)
