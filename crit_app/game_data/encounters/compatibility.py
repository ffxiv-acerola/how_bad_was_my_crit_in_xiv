"""Group supported encounters by expansion and content type."""

from enum import StrEnum

from .specs import ENCOUNTER_SPECS, ContentType, EncounterSpec


class Expansion(StrEnum):
    """Game expansions with supported encounters, newest first."""

    DAWNTRAIL = "Dawntrail"
    ENDWALKER = "Endwalker"


EXPANSION_BY_LEVEL: dict[int, Expansion] = {
    100: Expansion.DAWNTRAIL,
    90: Expansion.ENDWALKER,
}

CONTENT_TYPE_ORDER: tuple[ContentType, ...] = (
    ContentType.ULTIMATE,
    ContentType.RAID,
    ContentType.EXTREME,
    ContentType.UNREAL,
)

UNSUPPORTED_CONTENT: dict[Expansion, tuple[str, ...]] = {
    Expansion.ENDWALKER: (
        "Asphodelos (Savage)",
        "Abyssos (Savage)",
        "Extreme trials before EX6",
        "Dragonsong's Reprise (Ultimate)",
        "The Omega Protocol (Ultimate)",
    ),
}


def expansion_for_level(level: int) -> Expansion:
    """Return the expansion in which content of a given level was current.

    Parameters
    ----------
    level
        Level the encounter is played at.

    Returns
    -------
    Expansion
        The expansion for the level.

    Raises
    ------
    ValueError
        If no supported expansion uses the level.
    """
    try:
        return EXPANSION_BY_LEVEL[level]
    except KeyError:
        raise ValueError(f"No supported expansion for level {level}.") from None


def supported_encounters_by_expansion() -> (
    dict[Expansion, dict[ContentType, list[EncounterSpec]]]
):
    """Group encounters supporting player or party analysis.

    Returns
    -------
    dict[Expansion, dict[ContentType, list[EncounterSpec]]]
        Expansions newest first, then content types in display order. Encounters
        are sorted by ID and categories without encounters are omitted.

    Raises
    ------
    ValueError
        If an encounter has a level with no supported expansion.
    """
    grouped: dict[Expansion, dict[ContentType, list[EncounterSpec]]] = {}
    for expansion in Expansion:
        by_type: dict[ContentType, list[EncounterSpec]] = {}
        for content_type in CONTENT_TYPE_ORDER:
            specs = sorted(
                (
                    spec
                    for spec in ENCOUNTER_SPECS.values()
                    if spec.content_type is content_type
                    and expansion_for_level(spec.level) is expansion
                    and (spec.player_analyzeable or spec.party_analyzeable)
                ),
                key=lambda spec: spec.encounter_id,
            )
            if specs:
                by_type[content_type] = specs
        if by_type:
            grouped[expansion] = by_type
    return grouped
