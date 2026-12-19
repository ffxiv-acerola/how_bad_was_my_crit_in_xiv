"""Plot the party rotation DPS distribution and shortened kill probabilities."""

from math import ceil, floor, log10, sqrt

import numpy as np
import plotly.graph_objects as go
from scipy.integrate import cumulative_trapezoid

from crit_app_v2.figures.style import (
    ACTUAL_COLOR,
    DISTRIBUTION_COLOR,
    style_player_figure,
)
from crit_app_v2.party_analysis.calculation.results import PartyAnalysisResult


def make_party_rotation_pdf_figure(result: PartyAnalysisResult) -> go.Figure:
    """Plot the party DPS density and observed DPS using active fight time.

    Parameters
    ----------
    result
        Saved party result with the compact total-damage PDF and full-resolution
        observed percentile.

    Returns
    -------
    go.Figure
        Party DPS plot with independently calculated moments and an observed point.
    """
    distribution = result.full_distribution
    duration = result.active_dps_time
    support = distribution.support / duration
    density = distribution.density * duration
    cumulative = np.clip(cumulative_trapezoid(density, support, initial=0.0), 0.0, 1.0)
    actual_dps = result.observed_damage / duration
    actual_density = float(np.interp(actual_dps, support, density, left=0.0, right=0.0))
    visible = support[density > density.max() * 1e-4]

    figure = go.Figure()
    figure.add_scatter(
        x=support,
        y=density,
        name="DPS distribution",
        mode="lines",
        line={"color": DISTRIBUTION_COLOR, "width": 3},
        hovertext=[f"Percentile: {value:.1%}" for value in cumulative],
    )
    figure.add_scatter(
        x=[actual_dps],
        y=[actual_density],
        mode="markers",
        name="Actual DPS",
        marker={"size": 14, "color": ACTUAL_COLOR},
        hovertext=f"Percentile: {result.percentile:.1%}",
    )
    figure.update_layout(
        title=(
            f"Party rotation DPS distribution: μ = {distribution.mean / duration:,.0f} DPS, "
            f"σ = {sqrt(distribution.variance) / duration:,.0f} DPS, γ = {distribution.skewness:.3f}"
        ),
        xaxis_title="Damage per second (DPS)",
        yaxis_title="Frequency",
        height=500,
        margin={"l": 50, "r": 40, "t": 80, "b": 40},
    )
    lower = min(float(visible[0]), actual_dps)
    upper = max(float(visible[-1]), actual_dps)
    if lower == upper:
        lower, upper = float(support[0]), float(support[-1])
    padding = (upper - lower) * 0.02
    figure.update_xaxes(range=[lower - padding, upper + padding])
    return style_player_figure(figure)


def _format_duration(seconds: float) -> str:
    """Format an elapsed plot coordinate as minutes, seconds and milliseconds.

    Parameters
    ----------
    seconds
        Elapsed fight time in seconds.

    Returns
    -------
    str
        Duration label in mm:ss.mmm format.
    """
    minutes, remainder = divmod(round(seconds * 1000), 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    return f"{minutes:02d}:{whole_seconds:02d}.{milliseconds:03d}"


def make_kill_time_graph(result: PartyAnalysisResult) -> go.Figure:
    """Plot chances of killing by the actual and shortened fight times.

    Parameters
    ----------
    result
        Whole-fight kill result with probabilities calculated before compaction.

    Returns
    -------
    go.Figure
        Log-scale bar chart of the observed and theoretical kill deadlines.
        Exact zero probabilities are labelled at the bottom of the chart.

    Raises
    ------
    ValueError
        If no shortened-fight probabilities are available.
    """
    if not result.kill or not result.kill_probabilities:
        raise ValueError("Kill-time results are unavailable for this analysis.")

    deadlines = sorted(
        (result.fight_duration - seconds, chance)
        for seconds, chance in result.kill_probabilities.items()
    )
    actual = (result.fight_duration, 1.0 - result.percentile)
    points = [*deadlines, actual]
    positive = [chance for _, chance in points if chance > 0]
    lower_exponent = floor(log10(min(positive))) - 1 if positive else -3
    stride = max(1, ceil(-lower_exponent / 8))
    exponents = sorted({*range(0, lower_exponent - 1, -stride), lower_exponent})
    ticks = [10.0**exponent for exponent in exponents]
    figure = go.Figure()
    hover = "<b>Kill time: %{customdata[0]}</b><br>Chance of killing by this time: %{customdata[1]}<extra>%{fullData.name}</extra>"
    for name, color, values in (
        ("Actual KT", ACTUAL_COLOR, [actual]),
        ("Theoretical KT", DISTRIBUTION_COLOR, deadlines),
    ):
        figure.add_bar(
            x=[time for time, _ in values],
            y=[chance for _, chance in values],
            name=name,
            marker_color=color,
            customdata=[
                [_format_duration(time), f"{chance * 100:.4g}%"]
                for time, chance in values
            ],
            hovertemplate=hover,
        )
    for time, chance in points:
        if chance == 0:
            figure.add_annotation(
                x=time, y=0.03, xref="x", yref="paper", text="0%", showarrow=False
            )
    figure.update_layout(
        xaxis={
            "title": "Kill time (KT)",
            "tickmode": "array",
            "tickvals": [time for time, _ in points],
            "ticktext": [_format_duration(time) for time, _ in points],
        },
        yaxis={
            "title": "% of kills at or before KT",
            "type": "log",
            "range": [lower_exponent, 0],
            "tickmode": "array",
            "tickvals": ticks,
            "ticktext": [f"{value * 100:.4g}%" for value in ticks],
        },
        height=460,
        margin={"l": 65, "r": 40, "t": 40, "b": 55},
        bargap=0.25,
    )
    return style_player_figure(figure)
