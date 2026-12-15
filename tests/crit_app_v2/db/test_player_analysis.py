"""Tests for player-analysis database helpers."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from threading import Event

import pytest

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
        player_id=1,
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
        player_id=record.player_id,
        main_stat_pre_bonus=record.main_stat_pre_bonus,
        secondary_stat_pre_bonus=record.secondary_stat_pre_bonus,
        determination=record.determination,
        speed=record.speed,
        critical_hit=record.critical_hit,
        direct_hit=record.direct_hit,
        weapon_damage=record.weapon_damage,
        delay=record.delay,
        party_bonus=record.party_bonus,
        job_build_provider=record.job_build_provider,
        job_build_url=record.job_build_url,
        job_build_id=record.job_build_id,
        job_build_index=record.job_build_index,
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


def test_prior_search_distinguishes_player_ids(app_database) -> None:
    """Do not reuse another player's analysis when all build inputs match."""
    record = _record()
    player_analysis.update_report_table(record)
    assert _search(record, player_id=2) == (None, False)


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


def test_concurrent_save_reuses_one_analysis(app_database, query_database, monkeypatch) -> None:
    """Concurrent saves with different provider links publish one calculation."""
    first_searched = Event()
    second_searched = Event()
    search = player_analysis.search_prior_player_analyses

    def coordinated_search(*args, **kwargs):
        """Hold the first search open while the second save starts."""
        result = search(*args, **kwargs)
        if not first_searched.is_set():
            first_searched.set()
            second_searched.wait(timeout=1)
        else:
            second_searched.set()
        return result

    monkeypatch.setattr(player_analysis, "search_prior_player_analyses", coordinated_search)

    def save(analysis_id: str) -> str:
        """Save a completed analysis with the given ID."""
        record = _record(
            analysis_id=analysis_id,
            job_build_provider="etro.gg" if analysis_id == "first" else "xivgear.app",
            job_build_url=f"https://example.com/{analysis_id}",
        )
        creation = player_analysis.PlayerAnalysisCreationRecord(analysis_id=analysis_id, creation_ts=datetime.now())
        return player_analysis.save_player_analysis_if_new(record, creation)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(save, "first")
        assert first_searched.wait(timeout=5)
        second = executor.submit(save, "second")
        results = [first.result(timeout=5), second.result(timeout=5)]

    assert results[0] == results[1]
    assert query_database("SELECT analysis_id FROM report") == [(results[0],)]
    assert query_database("SELECT analysis_id FROM creation_player_analysis") == [(results[0],)]


def test_analysis_save_rolls_back_if_creation_write_fails(app_database, query_database) -> None:
    """A failed creation timestamp write must not publish the report."""
    with closing(sqlite3.connect(app_database)) as connection, connection:
        connection.execute(
            "CREATE TRIGGER fail_creation BEFORE INSERT ON creation_player_analysis "
            "BEGIN SELECT RAISE(ABORT, 'creation failed'); END"
        )
    record = _record()
    creation = player_analysis.PlayerAnalysisCreationRecord(analysis_id=record.analysis_id, creation_ts=datetime.now())

    with pytest.raises(sqlite3.IntegrityError, match="creation failed"):
        player_analysis.save_player_analysis_if_new(record, creation)

    assert query_database("SELECT analysis_id FROM report") == []


def test_analysis_save_reuses_matches_but_saves_different_stats(app_database, query_database) -> None:
    """Keep distinct builds while leaving an existing matching analysis unchanged."""
    for analysis_id, critical_hit in (("first", 2500), ("duplicate", 2500), ("different", 2501)):
        record = _record(analysis_id=analysis_id, critical_hit=critical_hit)
        creation = player_analysis.PlayerAnalysisCreationRecord(analysis_id=analysis_id, creation_ts=datetime.now())
        result = player_analysis.save_player_analysis_if_new(record, creation)
        assert result == ("first" if analysis_id == "duplicate" else analysis_id)

    assert set(query_database("SELECT analysis_id FROM report")) == {("first",), ("different",)}
    assert set(query_database("SELECT analysis_id FROM creation_player_analysis")) == {("first",), ("different",)}


def test_save_reuses_analysis_for_different_reference(app_database):
    """Reuse the existing calculation and retain its original provider reference."""
    first = _record(analysis_id="first", job_build_provider="etro.gg", job_build_url="https://etro.gg/gearset/old")
    later = _record(
        analysis_id="later",
        job_build_provider="xivgear.app",
        job_build_url="https://xivgear.app/?page=sheet",
        job_build_index=2,
    )
    for record in (first, later):
        creation = player_analysis.PlayerAnalysisCreationRecord(
            analysis_id=record.analysis_id, creation_ts=datetime.now()
        )
        assert player_analysis.save_player_analysis_if_new(record, creation) == "first"
    saved = player_analysis.load_player_analysis_record("first")
    assert saved is not None
    assert (saved.job_build_provider, saved.job_build_url, saved.job_build_index) == (
        "etro.gg",
        "https://etro.gg/gearset/old",
        None,
    )


def test_concurrent_reuse_keeps_matching_reference(app_database):
    """Reuse a completed analysis when the original URL and selected set match."""
    for analysis_id in ("first", "later"):
        record = _record(
            analysis_id=analysis_id,
            job_build_provider="xivgear.app",
            job_build_url="https://xivgear.app/?page=sheet",
            job_build_index=2,
        )
        creation = player_analysis.PlayerAnalysisCreationRecord(analysis_id=analysis_id, creation_ts=datetime.now())
        assert player_analysis.save_player_analysis_if_new(record, creation) == "first"


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"job_build_provider": "etro.gg"},
        {"job_build_url": "https://xivgear.app/?page=other"},
        {"job_build_id": "different"},
        {"job_build_index": 3},
        {"job_build_provider": None, "job_build_url": None, "job_build_id": None, "job_build_index": None},
    ],
    ids=["same", "provider", "url", "legacy-id", "selected-set", "manual"],
)
def test_prior_search_ignores_build_reference(app_database, overrides):
    """Reuse matching calculations regardless of build provenance."""
    record = _record(
        job_build_provider="xivgear.app",
        job_build_url="https://xivgear.app/?page=sheet",
        job_build_id="old",
        job_build_index=2,
    )
    player_analysis.update_report_table(record)
    assert _search(record, **overrides) == ("analysis-id", False)


def test_prior_search_and_save_distinguish_party_bonus(app_database):
    """Different party bonuses produce distinct player calculations."""
    first = _record(analysis_id="first", party_bonus=1.05)
    other = _record(analysis_id="other", party_bonus=1.03)
    player_analysis.update_report_table(first)
    assert _search(first, party_bonus=1.05) == ("first", False)
    assert _search(first, party_bonus=1.03) == (None, False)
    creation = player_analysis.PlayerAnalysisCreationRecord(analysis_id="other", creation_ts=datetime.now())
    assert player_analysis.save_player_analysis_if_new(other, creation) == "other"


def test_analysis_save_requires_matching_creation_id(app_database, query_database) -> None:
    """Reject creation metadata for a different analysis without saving either row."""
    record = _record()
    creation = player_analysis.PlayerAnalysisCreationRecord(analysis_id="other", creation_ts=datetime.now())

    with pytest.raises(ValueError, match="same analysis ID"):
        player_analysis.save_player_analysis_if_new(record, creation)

    assert query_database("SELECT analysis_id FROM report") == []
    assert query_database("SELECT analysis_id FROM creation_player_analysis") == []
