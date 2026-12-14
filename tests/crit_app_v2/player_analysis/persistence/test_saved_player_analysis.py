"""Integration tests for loading and refreshing saved player analyses."""

import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.db import analysis_blobs, connection
from crit_app_v2.db.encounter import load_encounter, save_encounter
from crit_app_v2.db.player_analysis import (
    PlayerAnalysisRecord,
    load_player_analysis_record,
    update_report_table,
)
from crit_app_v2.db.schema import create_tables
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer, EncounterUrl
from crit_app_v2.game_data import Job, Role
from crit_app_v2.game_data.encounters import get_encounter_spec
from crit_app_v2.player_analysis.calculation import player_calculation
from crit_app_v2.player_analysis.calculation.dps_distribution import PlayerDpsDistribution
from crit_app_v2.player_analysis.persistence import load as saved
from crit_app_v2.player_analysis.persistence import save as save_player_analysis
from crit_app_v2.player_analysis.preparation.helpers import DISCRETIZATION_LEVEL_MAP


def _rotation(label: str) -> SimpleNamespace:
    """Build a pickleable stand-in for an FFLogs rotation."""
    return SimpleNamespace(
        rotation_df=pd.DataFrame({"action": [label]}),
        actions_df=pd.DataFrame({"amount": [10000]}),
        fight_dps_time=100.0,
        fight_name="Black Cat",
        fight_start_time=0.0,
    )


def _job_result() -> SimpleNamespace:
    """Build the raw fields consumed by the compact distribution model."""
    return SimpleNamespace(
        t=100.0,
        rotation_mean=100.0,
        rotation_variance=1.0,
        rotation_std=1.0,
        rotation_skewness=0.0,
        rotation_dps_distribution=np.array([0.1, 0.2, 0.1]),
        rotation_dps_support=np.array([100.0, 150.0, 200.0]),
        unique_actions_distribution={},
    )


@pytest.fixture
def saved_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Create a real report database and direct blob operations to temporary storage."""
    database_path = tmp_path / "test.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    with closing(sqlite3.connect(database_path)) as db:
        create_tables(db)
    encounter = Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[
            EncounterPlayer(
                player_name="Player", player_server="Server", player_id=12, pet_ids=[], job=Job.WARRIOR, role=Role.TANK
            )
        ],
        limit_break=None,
    )
    save_encounter(encounter)
    update_report_table(
        PlayerAnalysisRecord(
            analysis_id="saved-id",
            report_id="abcdefghijklmnop",
            fight_id=7,
            phase_id=0,
            encounter_name="Black Cat",
            active_dps_time=100,
            job="Warrior",
            player_id=12,
            main_stat_pre_bonus=4000,
            main_stat=4040,
            main_stat_type="strength",
            secondary_stat_pre_bonus=500,
            secondary_stat=500,
            secondary_stat_type="tenacity",
            determination=1500,
            speed=400,
            critical_hit=2000,
            direct_hit=1000,
            weapon_damage=100,
            delay=3.36,
            medication_amount=-1,
            party_bonus=1.01,
            job_build_id="build-id",
            job_build_provider="etro.gg",
        )
    )
    for name in ("load_rotation_blob", "load_distribution_blob", "save_rotation_blob"):
        monkeypatch.setattr(saved, name, partial(getattr(analysis_blobs, name), blob_uri=tmp_path))
    monkeypatch.setattr(
        save_player_analysis,
        "save_distribution_blob",
        partial(analysis_blobs.save_distribution_blob, blob_uri=tmp_path),
    )
    return tmp_path


def _set_flags(rotation: int, distribution: int) -> None:
    """Set both redo flags in the test report."""
    with connection.get_connection() as db:
        db.execute("UPDATE report SET redo_rotation_flag = ?, redo_dps_pdf_flag = ?", (rotation, distribution))


def test_saved_analysis_restores_selected_xivgear_link(saved_database: Path):
    """Load the selected XIVGear set through the public saved-analysis workflow."""
    from urllib.parse import parse_qs, urlsplit

    record = load_player_analysis_record("saved-id")
    assert record is not None
    update_report_table(
        record.model_copy(
            update={
                "job_build_provider": "xivgear.app",
                "job_build_url": "https://xivgear.app/?page=bis%7Ctest",
                "job_build_id": None,
                "job_build_index": 3,
            }
        )
    )
    analysis_blobs.save_rotation_blob("saved-id", _rotation("saved"), saved_database)
    analysis_blobs.save_distribution_blob(
        "saved-id", PlayerDpsDistribution.from_job_analysis(_job_result(), 100), saved_database
    )
    result = saved.load_saved_player_analysis("saved-id")
    assert result is not None
    assert parse_qs(urlsplit(result.job_build.job_build_url).query) == {"page": ["bis|test"], "selectedIndex": ["3"]}


@pytest.mark.parametrize(
    ("rotation_flag", "distribution_flag"),
    [(0, 0), (0, 1), (1, 0), (1, 1)],
    ids=["load-both", "redo-distribution", "redo-rotation", "redo-both"],
)
def test_saved_analysis_recomputes_only_flagged_blobs(
    saved_database: Path, monkeypatch: pytest.MonkeyPatch, rotation_flag: int, distribution_flag: int
) -> None:
    """Use flagged work in order and persist only the corresponding replacements."""
    _set_flags(rotation_flag, distribution_flag)
    old_rotation = _rotation("old")
    old_distribution = PlayerDpsDistribution.from_job_analysis(_job_result(), 100)
    if not rotation_flag:
        analysis_blobs.save_rotation_blob("saved-id", old_rotation, saved_database)
    if not distribution_flag:
        analysis_blobs.save_distribution_blob("saved-id", old_distribution, saved_database)
    builds = []
    calculations = []
    monkeypatch.setattr(saved, "build_rotation_table", lambda prepared: builds.append(prepared) or _rotation("new"))

    def calculate(prepared, rotation_df, fight_time, *, action_delta, **_kwargs):
        calculations.append((prepared, rotation_df.iloc[0, 0], fight_time, action_delta))
        return _job_result()

    monkeypatch.setattr(player_calculation, "rotation_analysis", calculate)
    result = saved.load_saved_player_analysis("saved-id")
    assert result is not None
    assert result.job_build.job_build_url == "https://etro.gg/gearset/build-id"
    assert result.job_build.role_build.role is Role.TANK
    assert result.job_build.role_build.stats.main_stat == 4000
    assert result.job_build.role_build.stats.tenacity == 500
    assert result.encounter_selection.encounter.encounter_name == "Black Cat"
    assert result.encounter_selection.phase_id == 0
    assert result.encounter_selection.player.player_id == 12
    assert result.rotation.rotation_df.iloc[0, 0] == ("new" if rotation_flag else "old")
    assert len(builds) == rotation_flag
    assert len(calculations) == distribution_flag
    if calculations:
        assert calculations[0][1] == ("new" if rotation_flag else "old")
        encounter_spec = get_encounter_spec(result.encounter_selection.encounter.encounter_id)
        assert encounter_spec is not None
        assert calculations[0][3] == DISCRETIZATION_LEVEL_MAP[encounter_spec.level]
    record = load_player_analysis_record("saved-id")
    assert record is not None
    assert (record.redo_rotation_flag, record.redo_dps_pdf_flag) == (0, 0)
    assert isinstance(analysis_blobs.load_distribution_blob("saved-id", saved_database), PlayerDpsDistribution)

    # A subsequent visit must reuse both v2 blobs without another calculation.
    again = saved.load_saved_player_analysis("saved-id")
    assert again is not None
    assert len(builds) == rotation_flag
    assert len(calculations) == distribution_flag


def test_failed_distribution_write_preserves_retry_flag(saved_database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed distribution write retains its flag while keeping the new rotation."""
    _set_flags(1, 1)
    builds = []
    monkeypatch.setattr(saved, "build_rotation_table", lambda prepared: builds.append(prepared) or _rotation("new"))
    monkeypatch.setattr(player_calculation, "rotation_analysis", lambda *_args, **_kwargs: _job_result())
    writer = save_player_analysis.save_distribution_blob

    def fail_write(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(save_player_analysis, "save_distribution_blob", fail_write)
    with pytest.raises(saved.SavedPlayerAnalysisError) as failure:
        saved.load_saved_player_analysis("saved-id")
    assert isinstance(failure.value.__cause__, OSError)
    assert failure.value.logged
    record = load_player_analysis_record("saved-id")
    assert record is not None
    assert (record.redo_rotation_flag, record.redo_dps_pdf_flag) == (0, 1)
    monkeypatch.setattr(save_player_analysis, "save_distribution_blob", writer)
    assert saved.load_saved_player_analysis("saved-id") is not None
    assert len(builds) == 1
    record = load_player_analysis_record("saved-id")
    assert record is not None and record.redo_dps_pdf_flag == 0


def test_failed_rotation_write_preserves_both_flags(saved_database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep both flags set and skip distribution work if the rotation write fails."""
    _set_flags(1, 1)
    monkeypatch.setattr(saved, "build_rotation_table", lambda _: _rotation("new"))

    def fail_write(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(saved, "save_rotation_blob", fail_write)
    monkeypatch.setattr(
        player_calculation, "rotation_analysis", lambda *_args, **_kwargs: pytest.fail("must not compute distribution")
    )
    with pytest.raises(saved.SavedPlayerAnalysisError) as failure:
        saved.load_saved_player_analysis("saved-id")
    assert isinstance(failure.value.__cause__, OSError)
    assert failure.value.logged
    record = load_player_analysis_record("saved-id")
    assert record is not None
    assert (record.redo_rotation_flag, record.redo_dps_pdf_flag) == (1, 1)


def test_saved_healer_ignores_legacy_strength_as_tenacity(saved_database: Path) -> None:
    """Reconstruct caster builds without treating their secondary strength as Tenacity."""
    with connection.get_connection() as db:
        db.execute("UPDATE encounter SET job = 'WhiteMage', role = 'Healer'")
        db.execute(
            "UPDATE report SET job = 'WhiteMage', secondary_stat_pre_bonus = 214, secondary_stat = 216, secondary_stat_type = 'strength'"
        )
    record = load_player_analysis_record("saved-id")
    assert record is not None
    prepared = saved.prepare_saved_player_analysis(record)
    assert prepared.player_input.stats.tenacity is None
    assert prepared.player_input.stats.secondary_stat_pre_bonus is None


def test_same_named_saved_players_resolve_by_id(saved_database: Path) -> None:
    """Resolve the selected player when a roster contains duplicate names."""
    assert saved.load_saved_player_analysis("missing-id") is None
    with connection.get_connection() as db:
        db.execute(
            "INSERT INTO encounter SELECT report_id, fight_id, encounter_id, last_phase_index, encounter_name, kill_time, player_name, player_server, 99, pet_ids, excluded_enemy_ids, job, role FROM encounter WHERE player_id = 12"
        )
    record = load_player_analysis_record("saved-id")
    assert record is not None
    assert saved.prepare_saved_player_analysis(record).player_input.player.player_id == 12


def test_saved_analysis_uses_recorded_bonus_after_roster_refresh(
    saved_database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recompute with the saved bonus when the refreshed roster has another role."""
    encounter = load_encounter("abcdefghijklmnop", 7)
    assert encounter is not None
    healer = EncounterPlayer(
        player_name="Healer",
        player_server="Server",
        player_id=13,
        pet_ids=[],
        job=Job.WHITE_MAGE,
        role=Role.HEALER,
    )
    encounter = encounter.model_copy(update={"players": (*encounter.players, healer)})
    save_encounter(encounter)
    _set_flags(1, 1)
    prepared_inputs = []

    def build_rotation(prepared):
        prepared_inputs.append(prepared)
        return _rotation("recomputed")

    monkeypatch.setattr(saved, "build_rotation_table", build_rotation)
    monkeypatch.setattr(player_calculation, "rotation_analysis", lambda *_args, **_kwargs: _job_result())

    result = saved.load_saved_player_analysis("saved-id")

    assert result is not None
    assert prepared_inputs[0].player_input.stats.party_bonus == 1.01
    assert prepared_inputs[0].player_input.stats.main_stat == 4040


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("DELETE FROM encounter", "unavailable"),
        ("UPDATE encounter SET player_id = 99", "missing or ambiguous"),
        ("UPDATE encounter SET encounter_id = -1", "not supported"),
    ],
    ids=["no-encounter", "player-absent", "unsupported-encounter"],
)
def test_saved_analysis_without_usable_encounter_context_is_rejected(
    saved_database: Path, statement: str, message: str
) -> None:
    """Raise a clear error when the stored roster or encounter cannot support the report."""
    with connection.get_connection() as db:
        db.execute(statement)
    record = load_player_analysis_record("saved-id")
    assert record is not None

    with pytest.raises(ValueError, match=message):
        saved.prepare_saved_player_analysis(record)


def test_recompute_failure_writes_an_error_row_and_reraises(saved_database: Path, monkeypatch) -> None:
    """Log a failed recomputation without hiding the original exception."""
    _set_flags(1, 0)

    def fail(_prepared):
        raise RuntimeError("fflogs exploded")

    monkeypatch.setattr(saved, "build_rotation_table", fail)

    with pytest.raises(saved.SavedPlayerAnalysisError) as failure:
        saved.load_saved_player_analysis("saved-id")
    assert failure.value.logged
    assert str(failure.value.__cause__) == "fflogs exploded"

    with connection.get_connection() as db:
        rows = db.execute("SELECT player_id, error_message FROM error_player_analysis").fetchall()
    assert rows == [(12, "fflogs exploded")]


def test_failure_to_log_does_not_mask_the_original_error(saved_database: Path, monkeypatch, caplog) -> None:
    """Re-raise the recomputation error even if writing the error row fails."""
    _set_flags(1, 0)

    def fail(_prepared):
        raise RuntimeError("fflogs exploded")

    def fail_logging(_record):
        raise OSError("db locked")

    monkeypatch.setattr(saved, "build_rotation_table", fail)
    monkeypatch.setattr(saved, "insert_error_player_analysis", fail_logging)

    with pytest.raises(saved.SavedPlayerAnalysisError) as failure:
        saved.load_saved_player_analysis("saved-id")
    assert not failure.value.logged
    assert str(failure.value.__cause__) == "fflogs exploded"
    assert "fflogs exploded" in caplog.text
    assert "db locked" in caplog.text
