"""Page shown when a URL does not match any route."""

import dash
import dash_mantine_components as dmc

dash.register_page(__name__, path="/404")


def layout() -> dmc.Container:
    """Render the not-found message with a link back to the analysis page."""
    return dmc.Container(
        dmc.Center(
            dmc.Stack(
                [
                    dmc.Title("404 Not Found", order=2),
                    dmc.Text("The link entered does not exist.", c="dimmed"),
                    dmc.Anchor(dmc.Button("Analyze a rotation"), href="/analysis"),
                ],
                align="center",
                className="fade-in",
            ),
            py="xl",
        ),
        size="sm",
        py="xl",
    )
