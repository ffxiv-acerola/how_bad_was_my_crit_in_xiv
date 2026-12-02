"""Tests for player result figure data."""

import numpy as np
import pandas as pd
import pytest

from crit_app_v2.figures.player_actions import (
    make_action_box_and_whisker_figure,
    make_action_percentile_df,
)
from crit_app_v2.figures.player_rotation import make_rotation_pdf_figure


def test_rotation_figure_uses_original_distribution_and_observed_dps(results_data) -> None:
    """Plot the stored support, density, and statistics without rescaling."""
    _, distribution = results_data
    figure = make_rotation_pdf_figure(distribution, 21.0)
    curve, actual = figure.data

    np.testing.assert_allclose(curve.x, distribution.rotation_dps_support)
    np.testing.assert_allclose(curve.y, distribution.rotation_dps_distribution)
    assert "μ = 20 DPS" in figure.layout.title.text
    assert "σ = 2 DPS" in figure.layout.title.text
    assert actual.x[0] == 21.0
    assert "Percentile" in actual.hovertext


def test_rotation_figure_keeps_outlying_actual_dps_in_view(results_data) -> None:
    """Include actual DPS even when it falls beyond the distribution tails."""
    _, distribution = results_data
    figure = make_rotation_pdf_figure(distribution, 100.0)

    assert figure.layout.xaxis.range[1] > 100.0


def test_action_figure_matches_observed_actions_to_box_rows(results_data) -> None:
    """Align horizontal boxes, actual markers, names, and percentile hover data."""
    rotation, distribution = results_data
    figure = make_action_box_and_whisker_figure(rotation, distribution)
    boxes, markers = figure.data

    assert boxes.orientation == "h"
    assert list(boxes.y) == list(markers.y)
    assert list(markers.x) == [10.0, 20.0]
    assert list(figure.layout.yaxis.labelalias.values()) == ["action a", "Action B"]
    assert "Actual DPS: 10" in markers.hovertext[0]
    assert "99th %" in markers.hovertext[0]


def test_action_percentiles_use_recorded_dps_and_original_distribution(results_data) -> None:
    """Use filtered action DPS and the stored distribution without rescaling."""
    rotation, distribution = results_data
    frame = make_action_percentile_df(rotation, distribution).set_index("action_name")

    assert frame.loc["action a", "actual_dps"] == 10.0
    assert frame.loc["Action B", "actual_dps"] == 20.0
    assert frame["median"].tolist() == [5.0, 5.0]
    assert frame.loc["action a", "actual_percentile"] == 1.0


@pytest.mark.parametrize("names", [["Other"], ["Action A", "ACTION A"]], ids=["missing", "ambiguous"])
def test_action_matching_rejects_missing_or_ambiguous_names(results_data, names) -> None:
    """Do not silently display a missing or ambiguous logged action."""
    rotation, distribution = results_data
    rotation.action_dps = pd.DataFrame({"ability_name": names, "amount": [10.0] * len(names)})

    with pytest.raises(ValueError, match="action"):
        make_action_percentile_df(rotation, distribution)


def test_empty_action_distributions_are_rejected(results_data) -> None:
    """Report a missing action distribution instead of returning an empty plot."""
    rotation, distribution = results_data
    distribution.unique_actions_distribution = {}

    with pytest.raises(ValueError, match="No action distributions"):
        make_action_percentile_df(rotation, distribution)
