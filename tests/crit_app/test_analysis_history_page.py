"""Tests for parsing legacy browser history timestamps."""

from unittest.mock import patch

with patch("dash.register_page"):
    from crit_app.pages.analysis_history import initialize_history_data


def test_initialize_history_data_accepts_space_and_iso_timestamps():
    """Mixed timestamp separators sort correctly and render formatted dates."""
    history = [
        {
            "analysis_scope": "Player analysis",
            "analysis_datetime": "2026-11-27 11:35:13.604161",
            "log_datetime": "2026-11-26 20:00:00",
            "encounter_short_name": "older",
            "analysis_id": "space",
        },
        {
            "analysis_scope": "Player analysis",
            "analysis_datetime": "2026-11-27T12:35:13.604161",
            "log_datetime": "2026-11-27T20:00:00.000000",
            "encounter_short_name": "newer",
            "analysis_id": "iso",
        },
    ]

    rows = initialize_history_data(history)

    assert [row["analysis_id"] for row in rows] == ["iso", "space"]
    assert rows[0]["analysis date"] == "2026-11-27 12:35 PM"
    assert rows[0]["log_datetime"] == "2026-11-27"
    assert rows[1]["analysis date"] == "2026-11-27 11:35 AM"
    assert rows[1]["log_datetime"] == "2026-11-26"
