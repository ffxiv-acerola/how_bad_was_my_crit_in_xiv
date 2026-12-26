"""Status card for a saved player analysis awaiting recomputation."""

import dash_mantine_components as dmc
from dash import html


def player_recompute_card(analysis_id: str) -> html.Div:
    """Show progress until the page callback replaces the card with results."""
    return html.Div(
        dmc.Container(
            dmc.Paper(
                html.Div(
                    dmc.Group(
                        [
                            dmc.Loader(size="sm"),
                            dmc.Text("Running your analysis again…"),
                        ]
                    ),
                    role="status",
                ),
                withBorder=True,
                shadow="sm",
                radius="md",
                p="xl",
            ),
            size="xl",
            py="xl",
        ),
        id={"type": "player-recompute", "analysis_id": analysis_id},
    )
