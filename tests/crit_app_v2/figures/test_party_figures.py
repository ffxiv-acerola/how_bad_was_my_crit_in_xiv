"""Check party figures against the saved calculation results."""

from dataclasses import replace

import numpy as np
import pytest

from crit_app_v2.figures.party import make_kill_time_graph, make_party_rotation_pdf_figure
from crit_app_v2.party_analysis.calculation.dps_distribution import PartyDamageDistribution
from crit_app_v2.party_analysis.calculation.results import PartyAnalysisResult


@pytest.fixture
def party_result():
    """Provide a compact party PDF and independently saved probabilities."""
    distribution = PartyDamageDistribution(
        np.array([100.0, 200.0, 300.0]), np.array([0.0, 0.01, 0.0]), 200.0, 100.0, 0.0
    )
    return PartyAnalysisResult(210.0, 10.0, 100.123, True, (), distribution, {}, 0.73, {2.5: 0.01, 5.0: 0.0})


def test_party_dps_uses_active_time_and_saved_percentile(party_result):
    """Convert the damage PDF to normalized DPS and preserve the exact observed percentile."""
    figure = make_party_rotation_pdf_figure(party_result)
    curve, observed = figure.data
    np.testing.assert_allclose(curve.x, [10.0, 20.0, 30.0])
    assert np.trapezoid(curve.y, curve.x) == pytest.approx(1.0)
    assert observed.x == (21.0,)
    assert observed.hovertext == "Percentile: 73.0%"
    np.testing.assert_allclose(party_result.full_distribution.support, [100.0, 200.0, 300.0])


def test_kill_time_graph_uses_saved_probabilities_and_deadlines(party_result):
    """Use the elapsed fight clock, original probabilities and explicit zero labels."""
    figure = make_kill_time_graph(party_result)
    actual, theoretical = figure.data
    assert actual.x == pytest.approx([100.123])
    assert actual.y == pytest.approx([0.27])
    assert theoretical.x == pytest.approx([95.123, 97.623])
    assert theoretical.y == pytest.approx([0.0, 0.01])
    assert figure.layout.yaxis.type == "log"
    assert figure.layout.annotations[0].text == "0%"
    assert actual.customdata[0][0] == "01:40.123"


def test_kill_time_graph_all_zero_probabilities(party_result):
    """Keep the log axis finite when all probabilities are exactly zero."""
    figure = make_kill_time_graph(replace(party_result, percentile=1.0, kill_probabilities={2.5: 0.0}))
    assert np.isfinite(figure.layout.yaxis.range).all()
    assert len(figure.layout.annotations) == 2


@pytest.mark.parametrize("kill,probabilities", [(False, {2.5: 0.01}), (True, {})], ids=["wipe", "phase"])
def test_ineligible_kill_time_graph(party_result, kill, probabilities):
    """Reject a wipe or an analysis without shortened probabilities."""
    with pytest.raises(ValueError):
        make_kill_time_graph(replace(party_result, kill=kill, kill_probabilities=probabilities))
