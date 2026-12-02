"""Tests for adapting player results to the Mantine table."""

from crit_app_v2.ui.player_results import make_rotation_percentile_table


def test_actual_row_is_highlighted_when_percentiles_coincide(results_data) -> None:
    """Format values and highlight only the actual result, not a matching percentile."""
    _, distribution = results_data
    table = make_rotation_percentile_table(distribution, actual_dps=21.0, actual_percentile=0.5)
    rows = table.children[1].children

    assert [cell.children for cell in rows[0].children] == ["5", "10.0%"]
    matching = [row for row in rows if row.children[1].children == "50.0%"]
    assert [row.children[0].children for row in matching] == ["5", "21"]
    assert not hasattr(matching[0], "bg")
    assert matching[1].bg is not None
