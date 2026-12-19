"""Regression coverage for matching rotation action names to FFLogs events."""

from fflogs_rotation.rotation import _unmatched_action_names


def test_action_matching_ignores_case_and_reports_missing_names():
    """Accept FFLogs capitalization while preserving unmatched rotation names."""
    assert _unmatched_action_names(
        ["the Wanderer's Minuet", "Missing Action"],
        ["The Wanderer's Minuet", "Another Action"],
    ) == {"Missing Action"}
