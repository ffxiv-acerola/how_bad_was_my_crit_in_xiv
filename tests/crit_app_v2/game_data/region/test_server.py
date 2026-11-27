"""Tests for region enums and the current world-region mapping."""

import pytest

from crit_app_v2.game_data import PatchRegion, Region, ServerRegion, world_to_region


@pytest.mark.parametrize(
    "server_region,patch_region",
    [
        (ServerRegion.NORTH_AMERICA, PatchRegion.GLOBAL),
        (ServerRegion.EUROPE, PatchRegion.GLOBAL),
        (ServerRegion.JAPAN, PatchRegion.GLOBAL),
        (ServerRegion.OCEANIA, PatchRegion.GLOBAL),
        (ServerRegion.KOREA, PatchRegion.KO),
        (ServerRegion.CHINA, PatchRegion.CN),
    ],
    ids=["na-global", "eu-global", "jp-global", "oc-global", "kr-korea", "cn-china"],
)
def test_server_region_resolves_to_patch_cadence(server_region: ServerRegion, patch_region: PatchRegion) -> None:
    """Map every FFLogs server region to its patch cadence."""
    assert server_region.patch_region is patch_region


def test_japan_analytics_region() -> None:
    """Japan's FFLogs region resolves to the Japan analytics region."""
    assert ServerRegion.JAPAN.analytics_region is Region.JAPAN


def test_world_to_region_returns_world_region() -> None:
    """Resolve a configured world name to its analytics region."""
    assert world_to_region("Adamantoise") is Region.NORTH_AMERICA


def test_world_to_region_rejects_unknown_world() -> None:
    """Reject world names absent from the static mapping."""
    with pytest.raises(ValueError, match="Unknown FFLogs player world"):
        world_to_region("Unknown World")
