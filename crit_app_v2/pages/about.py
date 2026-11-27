"""About page describing what the analysis models and how it works."""

import dash
import dash_mantine_components as dmc

from crit_app_v2.ui.math_content import math_layout

dash.register_page(__name__, path="/about")

EXAMPLE_ANALYSIS_URL = (
    "https://howbadwasmycritinxiv.com/analysis/3d009fc6-5198-4bca-97df-a156c67fb908"
)


def _section(title: str, *body: object) -> dmc.Stack:
    """Build a titled block of paragraphs."""
    return dmc.Stack([dmc.Title(title, order=3), *body], gap="xs")


def layout() -> dmc.Container:
    """Render the About page."""
    return dmc.Container(
        dmc.Paper(
            dmc.Stack(
                [
                    dmc.Title("About howbadwasmycritinxiv.com", order=2),
                    _section(
                        "Does this account for...",
                        dmc.Text(
                            "In most cases, yes. Damage variance due to different hit "
                            "types (normal, critical, direct, and critical-direct) are "
                            "accounted for along with the ±5% damage roll. Even the "
                            "small gaps in the damage support due to integer math are "
                            "accounted for. Rotational variance, like Minor Arcana or "
                            "action procs are not accounted for because they cannot be "
                            "reliably inferred from a log. This site only analyzes "
                            "what is reported FFLogs and does not attempt to make any "
                            "rotational inferences."
                        ),
                        dmc.Text(
                            "Most aspects of the battle system are also accounted for, "
                            "including potency falloff from multi-hit damage, damage "
                            "buffs, hit type buffs (including how they interact with "
                            "guaranteed hit types, i.e. Chain Stratagem + Midare "
                            "Setsugekka), and pet potency."
                        ),
                    ),
                    _section(
                        "Why do I need to enter a job build?",
                        dmc.Text(
                            "Your job build is needed to compute how much damage each "
                            "action does before any sort of damage variability as well "
                            "as your critical hit rate and direct hit rate to "
                            "accurately model damage variability. ACT and FFLogs is "
                            "unable to reliably gather this information, so it must be "
                            "explicitly specified."
                        ),
                    ),
                    _section(
                        "Is there an example with everything already filled out?",
                        dmc.Anchor("Right here.", href=EXAMPLE_ANALYSIS_URL),
                    ),
                    _section(
                        "Who is this site for?",
                        dmc.Text(
                            [
                                "This sort of analysis is most helpful to people who "
                                "have a rotation/kill time largely planned out and "
                                "wish to see damage varied from run-to-run, or how "
                                "likely a higher-DPS run is and by how much DPS. This "
                                "site will not tell you how to improve your rotation "
                                "- a site like ",
                                dmc.Anchor(
                                    "xivanalysis",
                                    href="https://xivanalysis.com/",
                                    target="_blank",
                                ),
                                " is better-suited for that. In general, being able "
                                "to perform a better rotation will have a much larger "
                                "impact on damage dealt than good crit RNG.",
                            ]
                        ),
                    ),
                    _section(
                        "How are damage distributions calculated (short)?",
                        dmc.Text("Lots of convolutions."),
                    ),
                    _section(
                        "How are damage distributions calculated (longer)?",
                        math_layout,
                    ),
                ],
                gap="lg",
            ),
            withBorder=True,
            shadow="sm",
            radius="md",
            p="xl",
        ),
        size="xl",
        py="xl",
    )
