"""Tests for percentile-dependent player result messaging."""

import dash_mantine_components as dmc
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
        actual_dps=None,
        distribution=None,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )

    rendered = str(summary.to_plotly_json())
    assert "Unable to display the result percentile" in rendered
    assert "Your DPS corresponded" not in rendered


def test_interpretation_is_initially_collapsed(results_data) -> None:
    """Keep the new interpretation accordion closed until the user opens it."""
    _, distribution = results_data
    summary = player_result_summary(
        player_name="Player",
        percentile=0.5,
        actual_dps=7.0,
        distribution=distribution,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )
    accordion = next(c for c in summary._traverse() if isinstance(c, dmc.Accordion))
    assert getattr(accordion, "value", None) is None


@pytest.mark.parametrize("percentile", [0.5, None], ids=["result", "unavailable"])
def test_raw_dps_notice_is_always_visible(results_data, percentile) -> None:
    """Show the raw DPS caveat outside the collapsed accordion."""
    _, distribution = results_data
    summary = player_result_summary(
        player_name="Player",
        percentile=percentile,
        actual_dps=7.0 if percentile is not None else None,
        distribution=distribution if percentile is not None else None,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )
    accordion = next((c for c in summary._traverse() if isinstance(c, dmc.Accordion)), None)
    notice = next(c for c in summary._traverse() if getattr(c, "id", None) == "raw-dps-notice")
    assert "not an FFLogs percentile" in str(notice)
    assert accordion is None or notice not in list(accordion._traverse())
    assert any(
        getattr(c, "id", None) == {"type": "result-interpretation-open", "analysis_id": "analysis-id"}
        for c in notice._traverse()
    )


def test_copy_and_xivanalysis_actions_are_accessible(results_data) -> None:
    """Present copy and external analysis actions together, with copy feedback."""
    _, distribution = results_data
    summary = player_result_summary(
        player_name="Player",
        percentile=0.5,
        actual_dps=7.0,
        distribution=distribution,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )
    group = next(
        c
        for c in summary._traverse()
        if isinstance(c, dmc.Group) and any(isinstance(child, dmc.CopyButton) for child in c.children)
    )
    copy = next(c for c in group._traverse() if isinstance(c, dmc.CopyButton))
    assert "Copy analysis link" in str(copy.children)
    assert "Copied" in str(copy.copiedChildren)
    assert copy.buttonProps["aria-label"] == "Copy analysis link"
    link = next(c for c in group._traverse() if getattr(c, "id", None) == "xivanalysis-link")
    assert link.href == "https://xivanalysis.com/"


@pytest.mark.parametrize(
    ("percentile", "direction", "reference", "difference"),
    [
        (0.0, "likely be higher", "95th percentile", "3"),
        (0.249, "likely be higher", "95th percentile", "3"),
        (0.25, "slightly more likely to be higher", "95th percentile", "3"),
        (0.399, "slightly more likely to be higher", "95th percentile", "3"),
        (0.4, "near the middle", "95th percentile", "3"),
        (0.6, "near the middle", "95th percentile", "3"),
        (0.601, "slightly more likely to be lower", "95th percentile", "3"),
        (0.75, "slightly more likely to be lower", "95th percentile", "3"),
        (0.751, "likely be lower", "95th percentile", "3"),
        (0.899, "likely be lower", "95th percentile", "3"),
        (0.9, "likely be lower", "50th percentile", "2"),
        (1.0, "likely be lower", "50th percentile", "2"),
    ],
    ids=[
        "zero",
        "below-25",
        "25",
        "below-40",
        "40",
        "60",
        "above-60",
        "75",
        "above-75",
        "below-90",
        "90",
        "100",
    ],
)
def test_interpretation_thresholds_and_dps_comparison(
    results_data, percentile, direction, reference, difference
) -> None:
    """Use the result's percentile and distribution for the interpretation."""
    _, distribution = results_data
    summary = player_result_summary(
        player_name="Player",
        percentile=percentile,
        actual_dps=7.0,
        distribution=distribution,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )

    rendered = str(summary.to_plotly_json())
    assert direction in rendered
    assert reference in rendered
    assert f"{difference} DPS" in rendered


@pytest.mark.parametrize(
    ("actual_dps", "expected"),
    [(12.0, "2 DPS lower than"), (10.0, "about the same DPS as")],
    ids=["reference-below-actual", "reference-equals-actual"],
)
def test_comparison_handles_coarse_distribution(results_data, actual_dps, expected) -> None:
    """Avoid claiming a sampled reference exceeds an equal or higher actual DPS."""
    _, distribution = results_data
    summary = player_result_summary(
        player_name="Player",
        percentile=0.8,
        actual_dps=actual_dps,
        distribution=distribution,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )
    assert expected in str(summary.to_plotly_json())


@pytest.mark.parametrize(
    ("percentile", "warns"),
    [(0.0, True), (0.0004, True), (0.001, False), (0.9996, True), (1.0, True)],
    ids=["zero", "rounds-to-zero", "not-zero", "rounds-to-100", "100"],
)
def test_extreme_displayed_percentiles_suggest_checking_gear(results_data, percentile, warns) -> None:
    """Warn when the displayed percentile rounds to an extreme."""
    _, distribution = results_data
    summary = player_result_summary(
        player_name="Player",
        percentile=percentile,
        actual_dps=7.0,
        distribution=distribution,
        analysis_id="analysis-id",
        xivanalysis_url="https://xivanalysis.com/",
    )
    assert ("double-check your gearset stats" in str(summary.to_plotly_json())) is warns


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
