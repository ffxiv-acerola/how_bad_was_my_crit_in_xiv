"""Tests for percentile-dependent player result messaging."""

import pytest

from crit_app_v2.ui.player_results import (
    player_result_summary,
    rotation_percentile_text,
)


def test_missing_percentile_renders_an_unavailable_result() -> None:
    """Render the unavailable state when a saved result has no percentile."""
    summary = player_result_summary(
        player_name="Player",
        percentile=None,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )

    rendered = str(summary.to_plotly_json())
    assert "Unable to display the result percentile" in rendered
    assert "Your DPS corresponded" not in rendered


@pytest.mark.parametrize(
    ("percentile", "expected"),
    [
        (0.0, "On second thought, let's pretend this run never happened..."),
        (0.2, "On second thought, let's pretend this run never happened..."),
        (0.4, "BADBADNOTGOOD."),
        (0.65, "Mid."),
        (0.85, "Actually pretty good."),
        (0.95, "Really good."),
        (0.99, "Incredibly good."),
        (1.0, "Personally blessed by Yoshi-P himself."),
    ],
    ids=["zero", "20th", "40th", "65th", "85th", "95th", "99th", "100th"],
)
def test_percentile_text_uses_legacy_boundaries(percentile, expected) -> None:
    """Choose the result message using the legacy inclusive boundaries."""
    assert rotation_percentile_text(percentile) == expected


@pytest.mark.parametrize("percentile", [-0.01, 1.01, float("nan")], ids=["negative", "above-one", "nan"])
def test_percentile_text_rejects_invalid_values(percentile) -> None:
    """Do not assign a success-shaped message to an invalid percentile."""
    with pytest.raises(ValueError):
        rotation_percentile_text(percentile)
