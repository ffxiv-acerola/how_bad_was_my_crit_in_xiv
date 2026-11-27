"""Tests for player-analysis database helpers."""

import sqlite3
from contextlib import closing

from crit_app_v2.db import player_analysis
from crit_app_v2.game_data import Job


def _record(**overrides) -> player_analysis.PlayerAnalysisRecord:
    """Build a valid report record, overriding any field."""
    values = dict(
        analysis_id="analysis-id",
        report_id="abcdefghijklmnop",
        fight_id=7,
        phase_id=0,
        encounter_name="Encounter",
        active_dps_time=100.0,
        job="WhiteMage",
        player_name="Player",
        main_stat_pre_bonus=5000,
        main_stat=5050,
        main_stat_type="mind",
        secondary_stat_pre_bonus=None,
        secondary_stat=None,
        secondary_stat_type=None,
        determination=2000,
        speed=400,
        critical_hit=2500,
        direct_hit=1000,
        weapon_damage=145,
        delay=3.44,
        medication_amount=-1,
        party_bonus=1.05,
    )
    values.update(overrides)
    return player_analysis.PlayerAnalysisRecord(**values)


def _search(record: player_analysis.PlayerAnalysisRecord, **overrides):
    """Search for a prior analysis using the record's own values unless overridden."""
    values = dict(
        report_id=record.report_id,
        fight_id=record.fight_id,
        phase_id=record.phase_id,
        job=record.job,
        player_name=record.player_name,
        main_stat_pre_bonus=record.main_stat_pre_bonus,
        secondary_stat_pre_bonus=record.secondary_stat_pre_bonus,
        determination=record.determination,
        speed=record.speed,
        critical_hit=record.critical_hit,
        direct_hit=record.direct_hit,
        weapon_damage=record.weapon_damage,
        delay=record.delay,
    )
    values.update(overrides)
    return player_analysis.search_prior_player_analyses(*values.values())


def test_retrieve_player_analysis_information_returns_none_when_missing(app_database) -> None:
    """A lookup without a matching report returns None."""
    assert player_analysis.retrieve_player_analysis_information("missing") is None


def test_search_prior_player_analyses_reads_named_redo_flags(app_database) -> None:
    """Return the matched ID and the rotation-recompute flag of a prior row."""
    record = _record()
    player_analysis.update_report_table(record)
    assert _search(record) == ("analysis-id", False)

    with closing(sqlite3.connect(app_database)) as db_connection, db_connection:
        db_connection.execute("update report set redo_rotation_flag = 1")

    assert _search(record) == ("analysis-id", True)
    assert _search(record, determination=1) == (None, False)


def test_search_prior_player_analyses_checks_tank_tenacity(app_database) -> None:
    """Require matching Tenacity for a tank while ignoring it for other roles."""
    tank = _record(
        analysis_id="tank-analysis",
        job=Job.WARRIOR.value,
        main_stat_type="strength",
        secondary_stat_pre_bonus=900,
        secondary_stat=900,
        secondary_stat_type="tenacity",
        delay=3.36,
    )
    player_analysis.update_report_table(tank)

    assert _search(tank, secondary_stat_pre_bonus=800) == (None, False)
    assert _search(tank) == ("tank-analysis", False)


def test_update_report_table_maps_typed_record_to_named_columns(app_database, query_database) -> None:
    """Write a typed player-analysis record using explicit report columns."""
    record = _record(job="Warrior", main_stat=4040)

    player_analysis.update_report_table(record)

    row = query_database("select analysis_id, job, main_stat, redo_dps_pdf_flag from report")[0]
    assert row == ("analysis-id", "Warrior", 4040, 0)
