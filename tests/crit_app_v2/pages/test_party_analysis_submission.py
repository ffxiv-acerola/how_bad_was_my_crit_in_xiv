"""Tests for the initial party-analysis readiness check."""

from unittest.mock import patch

import dash
import pytest

with patch("dash.register_page"):
    from crit_app_v2.pages import party_analysis


@pytest.mark.parametrize(
    ("clicks", "statuses", "expected"),
    [
        (None, ["Ready"], dash.no_update),
        (1, [], "Complete all player builds before analyzing the party."),
        (1, ["Incomplete", "Ready"], "Complete all player builds before analyzing the party."),
        (1, ["Ready", "Needs attention"], "Complete all player builds before analyzing the party."),
        (1, ["Ready", "Ready"], "Party analysis is not available yet."),
    ],
    ids=["unclicked", "empty", "incomplete", "invalid", "all-ready"],
)
def test_party_analysis_requires_all_builds_ready(clicks, statuses, expected):
    """Gate the placeholder analysis on a nonempty list of Ready statuses."""
    result = party_analysis.analyze_party(
        n_clicks=clicks,
        encounter={"draft": "unchanged"},
        fflogs_url="log",
        phase="0",
        gearset_links=[{"gearset_url": "example"}],
        loaded_builds={},
        stat_ids=[],
        stats=[],
        status_ids=[],
        statuses=statuses,
    )
    assert result == expected


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], "0 of 0 builds ready"),
        (["Incomplete", "Ready", "Needs attention"], "1 of 3 builds ready"),
        (["Ready", "Ready"], "2 of 2 builds ready"),
    ],
    ids=["empty", "partial", "complete"],
)
def test_party_build_readiness_counts_ready_statuses(statuses, expected):
    """Count Ready badges without treating other statuses as ready."""
    assert party_analysis.party_build_readiness(statuses=statuses) == expected
