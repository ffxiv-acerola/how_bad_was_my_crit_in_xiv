"""Tests for shared stat input and role requirements."""

from dataclasses import replace

import pytest

from crit_app_v2.game_data import ROLE_SPECS, STAT_INPUTS, Role, Stats
from crit_app_v2.game_data.roles import required_stats


@pytest.mark.parametrize("stat", list(Stats), ids=lambda stat: stat.value)
@pytest.mark.parametrize(
    ("position", "expected"),
    [("below", False), ("minimum", True), ("maximum", True), ("above", False)],
    ids=["below", "minimum", "maximum", "above"],
)
def test_stat_range_contains_inclusive_limits(stat, position, expected):
    """Accept both canonical endpoints and reject values just outside them."""
    limits = STAT_INPUTS[stat]
    value = {
        "below": limits.lower - 1,
        "minimum": limits.lower,
        "maximum": limits.upper,
        "above": limits.upper + 1,
    }[position]
    assert limits.contains(value) is expected


@pytest.mark.parametrize("requires_tenacity", [True, False], ids=["required", "not-applicable"])
def test_required_stats_uses_role_metadata(monkeypatch, requires_tenacity):
    """Follow role metadata for Tenacity while requiring all common stats."""
    monkeypatch.setitem(
        ROLE_SPECS,
        Role.HEALER,
        replace(ROLE_SPECS[Role.HEALER], requires_tenacity=requires_tenacity),
    )
    stats = required_stats(Role.HEALER)
    assert stats - {Stats.TENACITY} == set(Stats) - {Stats.TENACITY}
    assert (Stats.TENACITY in stats) is requires_tenacity
