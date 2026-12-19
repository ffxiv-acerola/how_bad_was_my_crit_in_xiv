"""Shared fixtures for crit_app_v2 tests."""

import os
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.build_providers.models import RoleBuildStatsModel, ValidatedRoleBuild
from crit_app_v2.db.schema import create_tables
from crit_app_v2.fflogs_encounters.models import (
    Encounter,
    EncounterPlayer,
    EncounterUrl,
)
from crit_app_v2.game_data import STAT_INPUTS, Job, Role, Stats
from crit_app_v2.player_analysis.calculation.dps_distribution import ActionDistribution, PlayerDpsDistribution
from crit_app_v2.player_analysis.preparation.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)

_test_storage = tempfile.TemporaryDirectory()
os.environ.update(
    {
        "FFLOGS_TOKEN": "test-token",
        "DB_URI": str(Path(_test_storage.name) / "reports.db"),
        "BLOB_URI": str(Path(_test_storage.name) / "blobs"),
        "DASH_CACHE_DIR": str(Path(_test_storage.name) / "dash-cache"),
        "DASH_DEBUG": "false",
        "PYTHON_DOTENV_DISABLED": "1",
    }
)


@pytest.fixture
def results_data() -> tuple[SimpleNamespace, PlayerDpsDistribution]:
    """Provide filtered actions and distributions with differing durations."""
    support = np.array([5.0, 10.0, 15.0])
    density = np.array([0.05, 0.1, 0.05])
    rotation = SimpleNamespace(
        action_dps=pd.DataFrame({"ability_name": ["Action A", "Action B"], "amount": [10.0, 20.0]}),
        fight_dps_time=100.0,
    )
    distribution = PlayerDpsDistribution(
        active_dps_t=50.0,
        analysis_t=100.0,
        rotation_mean=20.0,
        rotation_variance=4.0,
        rotation_std=2.0,
        rotation_skewness=0.0,
        rotation_dps_support=support,
        rotation_dps_distribution=density,
        unique_actions_distribution={
            "action a": ActionDistribution(support=support, dps_distribution=density),
            "Action B": ActionDistribution(support=support, dps_distribution=density),
        },
    )
    return rotation, distribution


@pytest.fixture
def app_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Create the production schema in a temporary database and point the app at it."""
    from crit_app_v2.db import connection

    database_path = tmp_path / "test.db"
    monkeypatch.setattr(connection, "DB_URI", database_path)
    with closing(sqlite3.connect(database_path)) as db_connection:
        create_tables(db_connection)
    return database_path


@pytest.fixture
def query_database(app_database: Path) -> Callable[..., list[tuple]]:
    """Return a helper that runs a read query against the temporary database."""

    def _query(sql: str, params: tuple = ()) -> list[tuple]:
        """Run ``sql`` and return all rows."""
        with closing(sqlite3.connect(app_database)) as db_connection:
            return db_connection.execute(sql, params).fetchall()

    return _query


def prepared_analysis(role: Role, job: Job) -> PreparedPlayerAnalysis:
    """Build a validated analysis fixture for a selected role and job."""
    player = EncounterPlayer(
        player_name="Tester",
        player_server="Server",
        player_id=21,
        pet_ids=[],
        job=job,
        role=role,
    )
    encounter = Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=2")),
        fight_id_resolved=2,
        encounter_id=93,
        encounter_name="Encounter",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[player],
        limit_break=None,
    )
    stats = RoleBuildStatsModel(
        main_stat=STAT_INPUTS[Stats.MAIN_STAT].lower,
        determination=STAT_INPUTS[Stats.DETERMINATION].lower,
        speed_stat=STAT_INPUTS[Stats.SPEED_STAT].lower,
        critical_hit=STAT_INPUTS[Stats.CRITICAL_HIT].lower,
        direct_hit=STAT_INPUTS[Stats.DIRECT_HIT].lower,
        weapon_damage=STAT_INPUTS[Stats.WEAPON_DAMAGE].lower,
        tenacity=(STAT_INPUTS[Stats.TENACITY].lower if role is Role.TANK else None),
    )
    player_stats = PlayerAnalysisStats(
        job=job,
        build=ValidatedRoleBuild(role=role, stats=stats),
        party_bonus=1.01,
    )
    return PreparedPlayerAnalysis(
        encounter=encounter,
        player_input=PlayerAnalysisInput(player=player, stats=player_stats),
        phase_id=0,
        encounter_level=100,
    )


@pytest.fixture
def make_prepared():
    """Return a factory building a validated analysis for a role and job."""
    return prepared_analysis
