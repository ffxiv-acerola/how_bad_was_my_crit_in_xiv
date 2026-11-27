"""Tests for restoring provider links saved in legacy report rows."""

import pytest

from crit_app_v2.build_providers.saved_url import saved_build_url


@pytest.mark.parametrize(
    ("build_id", "provider", "expected"),
    [
        (None, None, ""),
        ("abc", "unknown", ""),
        ("abc", "etro.gg", "https://etro.gg/gearset/abc"),
        ("abc&selectedIndex=2", "xivgear.app", "https://xivgear.app/?page=sl|abc&selectedIndex=2"),
        ("bis/whm/set&selectedIndex=1", "xivgear.app", "https://xivgear.app/?page=bis|whm|set&selectedIndex=1"),
    ],
    ids=["no-build", "unknown-provider", "etro", "xivgear-sheet", "xivgear-bis"],
)
def test_saved_build_url(build_id: str | None, provider: str | None, expected: str) -> None:
    """Restore known build URLs while retaining legacy XIVGear selections."""
    assert saved_build_url(build_id, provider) == expected
