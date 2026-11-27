"""Tests for grouping encounters by expansion and content type."""

import pytest

from crit_app_v2.game_data.encounters import (
    CONTENT_TYPE_ORDER,
    ENCOUNTER_SPECS,
    Expansion,
    expansion_for_level,
    supported_encounters_by_expansion,
)


@pytest.mark.parametrize(
    ("level", "expansion"),
    [(90, Expansion.ENDWALKER), (100, Expansion.DAWNTRAIL)],
    ids=["endwalker", "dawntrail"],
)
def test_expansion_for_level(level, expansion):
    """Levels map to the expansion in which that content was current."""
    assert expansion_for_level(level) is expansion


def test_unknown_level_is_rejected():
    """A level outside every supported expansion cannot be classified."""
    with pytest.raises(ValueError, match="level 80"):
        expansion_for_level(80)


def test_every_supported_encounter_appears_exactly_once():
    """Grouping neither drops nor duplicates an analyzeable encounter."""
    grouped = supported_encounters_by_expansion()
    listed = [spec.encounter_id for by_type in grouped.values() for specs in by_type.values() for spec in specs]
    expected = [
        spec.encounter_id for spec in ENCOUNTER_SPECS.values() if spec.player_analyzeable or spec.party_analyzeable
    ]
    assert sorted(listed) == sorted(expected)


def test_groups_use_the_expansion_of_their_level_and_display_order():
    """Expansions are newest first and content types follow the display order."""
    grouped = supported_encounters_by_expansion()
    assert list(grouped) == [Expansion.DAWNTRAIL, Expansion.ENDWALKER]
    for expansion, by_type in grouped.items():
        order = [CONTENT_TYPE_ORDER.index(content_type) for content_type in by_type]
        assert order == sorted(order)
        assert all(expansion_for_level(spec.level) is expansion for specs in by_type.values() for spec in specs)
