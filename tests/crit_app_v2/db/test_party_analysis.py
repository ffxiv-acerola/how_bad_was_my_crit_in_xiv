"""Tests for party-analysis persistence and party error logging."""

from collections.abc import Callable

from crit_app_v2.db import errors, party_analysis

PLAYER_IDS = [f"player-{i}" for i in range(1, 9)]


def _party_row(party_analysis_id: str = "party-1", analysis_ids: list[str] = PLAYER_IDS, redo: int = 0) -> tuple:
    """Build a full ``party_report`` row."""
    return (party_analysis_id, "abcdefghijklmnop", 7, 0, *analysis_ids, redo)


def test_party_analysis_id_validity(app_database) -> None:
    """Only stored, non-null party analysis IDs are valid."""
    party_analysis.update_party_report_table(_party_row())

    assert party_analysis.check_valid_party_analysis_id("party-1") is True
    assert party_analysis.check_valid_party_analysis_id("missing") is False
    assert party_analysis.check_valid_party_analysis_id(None) is False


def test_prior_party_analysis_is_found_by_player_analysis_ids(app_database) -> None:
    """A stored party is found from its eight player analyses, with its recompute flag."""
    party_analysis.update_party_report_table(_party_row(redo=1))

    assert party_analysis.check_prior_party_analysis_via_player_analyses(PLAYER_IDS) == ("party-1", 1)
    assert party_analysis.check_prior_party_analysis_via_player_analyses(PLAYER_IDS[::-1]) == ("party-1", 1)
    other = [f"other-{i}" for i in range(8)]
    assert party_analysis.check_prior_party_analysis_via_player_analyses(other) == (None, 0)


def test_prior_party_lookup_requires_exact_membership_for_smaller_parties(app_database) -> None:
    """Match nullable party slots without reusing a subset or repeated member."""
    party_analysis.update_party_report_table(_party_row("four", PLAYER_IDS[:4] + [None] * 4, redo=1))
    party_analysis.update_party_report_table(_party_row("five", PLAYER_IDS[:5] + [None] * 3))
    assert party_analysis.check_prior_party_analysis_via_player_analyses(PLAYER_IDS[:4][::-1]) == ("four", 1)
    assert party_analysis.check_prior_party_analysis_via_player_analyses(PLAYER_IDS[:5]) == ("five", 0)
    assert party_analysis.check_prior_party_analysis_via_player_analyses(PLAYER_IDS[:3]) == (None, 0)
    assert party_analysis.check_prior_party_analysis_via_player_analyses([PLAYER_IDS[0]] * 4) == (None, 0)
    assert party_analysis.check_prior_party_analysis_via_player_analyses([]) == (None, 0)


def test_unflag_party_report_recompute_clears_only_that_party(app_database, query_database) -> None:
    """Clearing the recompute flag updates ``party_report`` for the given ID only."""
    party_analysis.update_party_report_table(_party_row("party-1", redo=1))
    party_analysis.update_party_report_table(_party_row("party-2", redo=1))

    party_analysis.unflag_party_report_recompute("party-1")

    rows = query_database("select party_analysis_id, redo_analysis_flag from party_report order by 1")
    assert rows == [("party-1", 0), ("party-2", 1)]


def test_party_error_is_written_per_player(app_database, query_database: Callable[..., list[tuple]]) -> None:
    """Party errors write one row per player with that player's own values."""
    errors.insert_error_party_analysis(
        "abcdefghijklmnop",
        7,
        0,
        93,
        ["Warrior", "Paladin"],
        ["A", "B"],
        [11, 12],
        [4000, 4100],
        [500, "None"],
        [1500, 1600],
        [400, 410],
        [2000, 2100],
        [1000, 1100],
        [100, 100],
        [1.01, 1.03],
        -1,
        ["https://etro.gg/gearset/x", ""],
        "boom",
        "traceback",
    )

    rows = query_database(
        "select error_id, job, secondary_stat_no_buff, party_bonus, etro_url, error_active "
        "from error_party_analysis order by player_id"
    )
    assert rows == [
        ("pa-abcdefghijklmnop-7.0.11", "Warrior", 500, 1.01, "https://etro.gg/gearset/x", 1),
        ("pa-abcdefghijklmnop-7.0.12", "Paladin", None, 1.03, None, 1),
    ]
