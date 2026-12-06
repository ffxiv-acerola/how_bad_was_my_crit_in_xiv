"""Tests for analysis-page metadata."""

from crit_app_v2.ui.metas import (
    add_canonical_url_meta_tag,
    analysis_page_canonical_url,
    analysis_page_description,
    analysis_page_image_url,
    analysis_page_title,
    application_meta_tags,
)


def test_saved_analysis_page_metadata_personalizes_title_and_description(
    monkeypatch,
) -> None:
    """Personalize Dash's built-in social preview metadata for saved analyses."""
    monkeypatch.setattr(
        "crit_app_v2.ui.metas.player_analysis_meta_info",
        lambda analysis_id: ("Player", "Warrior", "Black Cat", 120.5),
    )

    expected_title = "Analysis: Player (WAR); Black Cat (02:00.500)"
    assert analysis_page_title("saved-id") == expected_title
    assert analysis_page_description("saved-id") == expected_title


def test_new_analysis_metadata_skips_saved_data_lookup(monkeypatch) -> None:
    """Use generic title and description for a new analysis page."""

    def unexpected_lookup(_analysis_id):
        raise AssertionError("new analysis must not query saved metadata")

    monkeypatch.setattr(
        "crit_app_v2.ui.metas.player_analysis_meta_info",
        unexpected_lookup,
    )

    assert analysis_page_title() == "Player analysis"
    assert analysis_page_description() == "Analyze crit RNG for FFXIV!"


def test_missing_saved_analysis_uses_default_social_metadata(monkeypatch) -> None:
    """Use generic title and description when no saved metadata is found."""
    monkeypatch.setattr(
        "crit_app_v2.ui.metas.player_analysis_meta_info",
        lambda _analysis_id: None,
    )

    assert analysis_page_title("missing-id") == "Player analysis"
    assert analysis_page_description("missing-id") == "Analyze crit RNG for FFXIV!"


def test_application_metadata_includes_discord_image_fields() -> None:
    """Add the recommended Open Graph image details to Dash's HTML head."""
    tags = {tag.get("property", tag.get("name")): tag["content"] for tag in application_meta_tags()}

    assert tags["og:site_name"] == "How bad was my crit in FFXIV?"
    assert tags["og:image:width"] == "1200"
    assert tags["og:image:height"] == "630"
    assert tags["og:image:alt"] == "How bad was my crit in FFXIV"
    assert analysis_page_image_url() == ("https://www.howbadwasmycritinxiv.com/assets/meta_image.png")


def test_analysis_canonical_url_is_absolute_and_encoded() -> None:
    """Return canonical URLs for analysis pages and reject unrelated routes."""
    assert analysis_page_canonical_url("/analysis") == ("https://www.howbadwasmycritinxiv.com/analysis")
    assert analysis_page_canonical_url("/analysis/saved-id") == (
        "https://www.howbadwasmycritinxiv.com/analysis/saved-id"
    )
    assert analysis_page_canonical_url("/analysis/a%2Fb") == ("https://www.howbadwasmycritinxiv.com/analysis/a%2Fb")
    assert analysis_page_canonical_url("/analysis-extra") is None


def test_canonical_meta_tag_is_inserted_before_html_head_closes() -> None:
    """Insert a canonical URL tag into the rendered HTML head."""
    document = "<html><head></head><body></body></html>"

    assert add_canonical_url_meta_tag(document, "https://example.test/analysis") == (
        '<html><head><meta property="og:url" content="https://example.test/analysis"></head><body></body></html>'
    )
