"""Page listing the encounters supported by the analyses."""

import dash
import dash_mantine_components as dmc

from crit_app.game_data.encounters import (
    UNSUPPORTED_CONTENT,
    ContentType,
    EncounterSpec,
    Expansion,
    supported_encounters_by_expansion,
)

dash.register_page(__name__, path="/compatibility", name="Supported Encounters")

CONTENT_TYPE_LABELS: dict[ContentType, str] = {
    ContentType.ULTIMATE: "Ultimates",
    ContentType.RAID: "Savage",
    ContentType.EXTREME: "Extreme Trials",
    ContentType.UNREAL: "Unreal",
}


def _support_badge(supported: bool) -> dmc.Badge:
    """Render a green or red support badge."""
    return dmc.Badge(
        "Yes" if supported else "No", color="green" if supported else "red"
    )


def _encounter_table(specs: list[EncounterSpec]) -> dmc.Table:
    """Render a table of encounters with their analysis support."""
    return dmc.Table(
        [
            dmc.TableThead(
                dmc.TableTr(
                    [
                        dmc.TableTh("Encounter"),
                        dmc.TableTh("Relevant patch"),
                        dmc.TableTh("Player"),
                        dmc.TableTh("Party"),
                    ]
                )
            ),
            dmc.TableTbody(
                [
                    dmc.TableTr(
                        [
                            dmc.TableTd(f"{spec.name} ({spec.short_name})"),
                            dmc.TableTd(spec.relevant_patch),
                            dmc.TableTd(_support_badge(spec.player_analyzeable)),
                            dmc.TableTd(_support_badge(spec.party_analyzeable)),
                        ]
                    )
                    for spec in specs
                ]
            ),
        ],
        highlightOnHover=True,
        withTableBorder=True,
    )


def _expansion_panel(
    expansion: Expansion, by_type: dict[ContentType, list[EncounterSpec]]
) -> dmc.AccordionItem:
    """Render one expansion's supported tables and unsupported notes."""
    sections: list[object] = []
    for content_type, specs in by_type.items():
        sections.append(dmc.Title(CONTENT_TYPE_LABELS[content_type], order=4))
        sections.append(_encounter_table(specs))
    unsupported = UNSUPPORTED_CONTENT.get(expansion)
    if unsupported:
        sections.append(
            dmc.Text(f"Not supported: {', '.join(unsupported)}.", c="dimmed", size="sm")
        )
    return dmc.AccordionItem(
        [
            dmc.AccordionControl(dmc.Title(expansion.value, order=3)),
            dmc.AccordionPanel(dmc.Stack(sections)),
        ],
        value=expansion.value,
    )


def layout() -> dmc.Container:
    """Render the supported encounters page."""
    grouped = supported_encounters_by_expansion()
    return dmc.Container(
        dmc.Paper(
            dmc.Stack(
                [
                    dmc.Title("Supported Encounters", order=2),
                    dmc.Text("Analyses are supported for the following encounters:"),
                    dmc.Accordion(
                        [
                            _expansion_panel(expansion, by_type)
                            for expansion, by_type in grouped.items()
                        ],
                        value=next(iter(grouped)).value,
                    ),
                    dmc.Text(
                        "All encounters from Shadowbringers and earlier are not "
                        "supported.",
                        fw=700,
                    ),
                    dmc.Text(
                        "The major limiting factor affecting compatibility is "
                        "correctly accounting for potencies and job mechanics for "
                        "every single job, as these often change after job "
                        "balancing/reworks/expansions. The current scope of this "
                        "site is to support analyses for whatever content is "
                        "currently relevant. Analyses will usually be accurate "
                        "within an expansion, but might not be across expansions."
                    ),
                ],
                gap="md",
            ),
            withBorder=True,
            shadow="sm",
            radius="md",
            p="xl",
        ),
        size="xl",
        py="xl",
    )
