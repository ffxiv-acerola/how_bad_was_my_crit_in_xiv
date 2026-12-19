"""Shared styling for player-analysis figures."""

from plotly.graph_objects import Figure

DISTRIBUTION_COLOR = "#009670"
DISTRIBUTION_FILL = "rgba(0, 150, 112, 0.4)"
ACTUAL_COLOR = "#F25F5C"


def style_player_figure(figure: Figure) -> Figure:
    """Apply the shared dark layout to a player-analysis figure."""
    figure.update_layout(
        template="plotly_dark",
        font={"family": "Arial, sans-serif"},
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "center",
            "x": 0.5,
        },
    )
    figure.update_xaxes(title_font={"size": 16}, tickfont={"size": 14})
    figure.update_yaxes(title_font={"size": 16}, tickfont={"size": 14}, automargin=True)
    return figure
