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


def test_saved_xivgear_url_reconstructs_selected_sheet_index():
    """Replace the selected sheet index while preserving the original route and fragment."""
    from urllib.parse import parse_qs, urlsplit

    result = saved_build_url(None, "xivgear.app", "https://xivgear.app/?page=bis%7Ctest&selectedIndex=1#details", 3)
    parsed = urlsplit(result)
    assert parse_qs(parsed.query) == {"page": ["bis|test"], "selectedIndex": ["3"]}
    assert parsed.fragment == "details"


def test_saved_xivgear_single_set_url_keeps_original_index():
    """Preserve onlySetIndex because the response-relative index is zero."""
    url = "https://xivgear.app/?page=sl%7Cabc&onlySetIndex=3"
    assert saved_build_url(None, "xivgear.app", url, 0) == url
