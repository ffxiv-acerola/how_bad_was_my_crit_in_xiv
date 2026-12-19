"""Exercise sequential party calculation, result publication and reuse."""

import json
import logging
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from threading import Event
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from crit_app_v2.db import analysis_blobs
from crit_app_v2.db.encounter import save_encounter
from crit_app_v2.db.player_analysis import flag_player_recompute, load_player_analysis_record, update_report_table
from crit_app_v2.fflogs_encounters.limit_break import LimitBreakHit
from crit_app_v2.game_data import Job, Role
from crit_app_v2.party_analysis import runs, workflow
from crit_app_v2.party_analysis.calculation import kill_time
from crit_app_v2.party_analysis.calculation import party_calculation as calculation
from crit_app_v2.party_analysis.persistence import save as persistence
from crit_app_v2.party_analysis.persistence.prior_analyses import find_prior_party_analyses
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.calculation import player_calculation
from crit_app_v2.player_analysis.persistence import save as player_save
from crit_app_v2.player_analysis.preparation.models import PlayerAnalysisInput


@dataclass
class _Rotation:
    """Pickleable rotation with a known full and clipped damage model."""

    kill: bool = True
    fight_start_time: float = 0
    fight_end_time: float = 100_000
    fight_dps_time: float = 100.0
    fight_name: str = "Black Cat"

    @property
    def rotation_df(self):
        return pd.DataFrame({"segment": ["full"]})

    @property
    def actions_df(self):
        return pd.DataFrame({"amount": [1040]})

    @property
    def action_dps(self):
        return pd.DataFrame({"amount": [10.4]})

    def make_rotation_df(self, actions_df, *, t_end_clip, return_clipped):
        assert return_clipped
        return pd.DataFrame({"segment": ["tail"]})


@pytest.fixture
def prepared_party(make_prepared, app_database):
    """Create four validated players sharing one trusted fight."""
    prepared = make_prepared(Role.MELEE, Job.DRAGOON)
    inputs = tuple(
        PlayerAnalysisInput(
            prepared.player_input.player.model_copy(update={"player_id": pid}), prepared.player_input.stats
        )
        for pid in range(1, 5)
    )
    encounter = prepared.encounter.model_copy(update={"players": tuple(entry.player for entry in inputs)})
    save_encounter(encounter)
    return PreparedPartyAnalysis(encounter=encounter, phase_id=0, encounter_level=100, players=inputs)


@pytest.fixture
def stub_calculations(monkeypatch, tmp_path):
    """Use real orchestration and blob persistence with synthetic FFLogs rotations."""
    calls = []
    monkeypatch.setattr(
        calculation, "load_limit_break_hits", lambda *_: (LimitBreakHit(95_000, 1, 5), LimitBreakHit(99_000, 1, 7))
    )

    def load_rotation(prepared):
        calls.append(("rotation", prepared.player_input.player.player_id))
        return _Rotation(fight_start_time=prepared.player_input.player.player_id * 100)

    def analyze(prepared, frame, analysis_time, **kwargs):
        assert analysis_time == 1
        segment = frame.iloc[0, 0]
        calls.append((segment, prepared.player_input.player.player_id))
        tail = np.array([0.1, 0.8, 0.1])
        if segment == "tail":
            support, mass, mean, variance = np.arange(0.0, 60.0, 20.0), tail, 20.0, 80.0
        else:
            support, mass, mean, variance = (
                np.arange(1000.0, 1100.0, 20.0),
                np.convolve([0.25, 0.5, 0.25], tail),
                1040.0,
                280.0,
            )
        return SimpleNamespace(
            t=1,
            rotation_dps_support=support,
            rotation_dps_distribution=mass,
            rotation_mean=mean,
            rotation_variance=variance,
            rotation_std=np.sqrt(variance),
            rotation_skewness=0.0,
            unique_actions_distribution={"action": {"support": support, "dps_distribution": mass}},
        )

    monkeypatch.setattr(calculation, "build_rotation_table", load_rotation)
    monkeypatch.setattr(player_calculation, "rotation_analysis", analyze)
    monkeypatch.setattr(kill_time, "rotation_analysis", analyze)
    monkeypatch.setattr(
        player_save, "save_player_analysis_blobs", partial(analysis_blobs.save_player_analysis_blobs, blob_uri=tmp_path)
    )
    monkeypatch.setattr(
        persistence, "save_party_analysis_blob", partial(analysis_blobs.save_party_analysis_blob, blob_uri=tmp_path)
    )
    monkeypatch.setattr(
        workflow, "load_party_analysis_blob", partial(analysis_blobs.load_party_analysis_blob, blob_uri=tmp_path)
    )
    monkeypatch.setattr(workflow, "load_rotation_blob", partial(analysis_blobs.load_rotation_blob, blob_uri=tmp_path))
    monkeypatch.setattr(
        workflow, "load_distribution_blob", partial(analysis_blobs.load_distribution_blob, blob_uri=tmp_path)
    )
    return calls


def test_completed_party_is_saved_reused_and_recomputed(prepared_party, stub_calculations, tmp_path, caplog):
    """Persist the full roster once, reuse it, and rebuild all linked players on redo."""
    party = prepared_party
    calls = stub_calculations
    updates = []

    def progress(*args):
        updates.append(args)

    with caplog.at_level(logging.INFO, logger="crit_app_v2.party_analysis.diagnostics"):
        outcome = workflow.run_party_analysis(party, find_prior_party_analyses(party), progress, run_id="first")
    assert not outcome.reused
    assert outcome.kill_time_count == 4
    assert calls[:8] == [("rotation", i) for i in range(1, 5)] + [("full", i) for i in range(1, 5)]
    assert calls[8:] == [("tail", i) for _ in range(4) for i in range(1, 5)]
    result = analysis_blobs.load_party_analysis_blob(outcome.analysis_id, tmp_path)
    assert result.observed_damage == pytest.approx(4172)
    assert result.full_distribution.mean == pytest.approx(4172)
    assert result.fight_duration == pytest.approx(99.9)
    assert result.kill_probabilities.keys() == {2.5, 5.0, 7.5, 10.0}
    assert result.percentile == pytest.approx(0.5, abs=1e-7)
    events = [json.loads(record.message) for record in caplog.records if record.name.endswith("diagnostics")]
    assert [event["stage"] for event in events].count("player_calculated") == 4
    clipped = [event for event in events if event["stage"] == "kill_time_calculated"]
    assert [event["removed_lb_damage"] for event in clipped] == [7, 7, 12, 12]
    assert all(event["party_analysis_id"] == outcome.analysis_id for event in events)
    assert len([event for event in events if event["stage"] == "kill_time_stages"]) == 4
    mass_events = [event for event in events if event["stage"] == "fourier_mass_correction"]
    assert [event["seconds_shortened"] for event in mass_events] == [2.5, 5.0, 7.5, 10.0]
    assert all(
        event["corrected_mass"] == pytest.approx(event["negative_mass"] + event["outside_mass"])
        for event in mass_events
    )

    prior = find_prior_party_analyses(party)
    assert prior.party_analysis_id == outcome.analysis_id
    player_ids = {pid: item.analysis_id for pid, item in prior.players.items()}
    for analysis_id in player_ids.values():
        display = analysis_blobs.load_distribution_blob(analysis_id, tmp_path)
        assert display.analysis_t == display.active_dps_t == 100
        assert display.rotation_mean == pytest.approx(10.4)
        assert display.rotation_variance == pytest.approx(280 / 100**2)
        assert display.unique_actions_distribution["action"].support[0] == pytest.approx(10)
    calls.clear()
    reused = workflow.run_party_analysis(party, prior, progress, run_id="reused")
    assert reused.reused and reused.analysis_id == outcome.analysis_id
    assert not calls

    # Preserve provider provenance when refreshing all linked player IDs.
    first_id = player_ids[1]
    record = load_player_analysis_record(first_id)
    update_report_table(record.model_copy(update={"job_build_provider": "etro", "job_build_id": "existing"}))
    flag_player_recompute(first_id)
    refreshed = workflow.run_party_analysis(party, find_prior_party_analyses(party), progress, run_id="refresh")
    assert refreshed.analysis_id == outcome.analysis_id and not refreshed.reused
    assert calls[:8] == [("rotation", i) for i in range(1, 5)] + [("full", i) for i in range(1, 5)]
    after = find_prior_party_analyses(party)
    assert {pid: item.analysis_id for pid, item in after.players.items()} == player_ids
    assert not after.needs_recompute and not any(item.needs_recompute for item in after.players.values())
    assert load_player_analysis_record(first_id).job_build_id == "existing"


def test_party_failure_is_recorded_before_publishing(prepared_party, stub_calculations, monkeypatch, query_database):
    """An early FFLogs failure prevents player work and records the error context."""

    def fail(_encounter, _phase):
        raise RuntimeError("LB load failed")

    monkeypatch.setattr(calculation, "load_limit_break_hits", fail)
    with pytest.raises(RuntimeError, match="LB load failed"):
        workflow.run_party_analysis(
            prepared_party, find_prior_party_analyses(prepared_party), lambda *_: None, run_id="failed"
        )
    assert not stub_calculations
    assert query_database("SELECT COUNT(*) FROM party_report") == [(0,)]
    assert query_database("SELECT COUNT(*) FROM report") == [(0,)]
    assert query_database("SELECT COUNT(*) FROM error_party_analysis") == [(4,)]


def test_failed_party_refresh_keeps_redo_flags(prepared_party, stub_calculations, monkeypatch):
    """An interrupted replacement remains eligible to rebuild the entire party."""
    party = prepared_party
    outcome = workflow.run_party_analysis(party, find_prior_party_analyses(party), lambda *_: None, run_id="first")
    prior = find_prior_party_analyses(party)
    first_id = prior.players[1].analysis_id
    flag_player_recompute(first_id)

    def fail(*_args, **_kwargs):
        raise OSError("replacement failed")

    monkeypatch.setattr(player_save, "save_player_analysis_blobs", fail)
    with pytest.raises(OSError, match="replacement failed"):
        workflow.run_party_analysis(party, find_prior_party_analyses(party), lambda *_: None, run_id="failed-refresh")
    flagged = find_prior_party_analyses(party)
    assert flagged.party_analysis_id == outcome.analysis_id
    assert flagged.needs_recompute
    assert flagged.players[1].needs_recompute


def test_new_party_reuses_matching_valid_player_ids(prepared_party, stub_calculations):
    """A build change produces a new party without duplicating unchanged players."""
    party = prepared_party
    first = workflow.run_party_analysis(party, find_prior_party_analyses(party), lambda *_: None, run_id="first")
    old = find_prior_party_analyses(party)
    entry = party.players[0]
    build = entry.stats.build.model_copy(
        update={"stats": entry.stats.build.stats.model_copy(update={"determination": entry.stats.determination + 1})}
    )
    changed = party.model_copy(
        update={
            "players": (
                PlayerAnalysisInput(entry.player, entry.stats.model_copy(update={"build": build})),
                *party.players[1:],
            )
        }
    )
    stub_calculations.clear()
    second = workflow.run_party_analysis(changed, find_prior_party_analyses(changed), lambda *_: None, run_id="changed")
    new = find_prior_party_analyses(changed)
    assert second.analysis_id != first.analysis_id
    assert new.players[1].analysis_id != old.players[1].analysis_id
    assert all(new.players[pid].analysis_id == old.players[pid].analysis_id for pid in (2, 3, 4))
    assert [call for call in stub_calculations if call[0] == "rotation"] == [("rotation", 1)]
    assert [call for call in stub_calculations if call[0] == "full"] == [("full", pid) for pid in (1, 2, 3, 4)]


@pytest.mark.parametrize("phase", [0, 2], ids=["wipe", "phase-kill"])
def test_party_without_kill_time_still_persists_full_distribution(
    prepared_party, stub_calculations, phase, monkeypatch, tmp_path
):
    """Wipes and selected phases publish full party results without clippings."""
    encounter = prepared_party.encounter.model_copy(update={"encounter_id": 1079, "last_phase_index": 5})
    party = PreparedPartyAnalysis(
        encounter=encounter, phase_id=phase, encounter_level=100, players=prepared_party.players
    )
    save_encounter(encounter)
    monkeypatch.setattr(calculation, "build_rotation_table", lambda *_: _Rotation(kill=phase != 0))
    monkeypatch.setattr(kill_time, "rotation_analysis", lambda *_a, **_kw: pytest.fail("Unexpected clipping"))
    outcome = workflow.run_party_analysis(party, find_prior_party_analyses(party), lambda *_: None, run_id="no-clip")
    saved = analysis_blobs.load_party_analysis_blob(outcome.analysis_id, tmp_path)
    assert outcome.kill_time_count == 0
    assert not saved.shortened_distributions and not saved.kill_probabilities
    assert saved.full_distribution.mean == pytest.approx(4172)


def test_party_run_waits_for_other_process_and_refreshes_prior(prepared_party, monkeypatch, tmp_path):
    """Block calculation while another process holds the lock, then look up prior results."""
    monkeypatch.setattr(runs, "DASH_CACHE_DIR", tmp_path)
    prior = find_prior_party_analyses(prepared_party)
    waiting = Event()
    looked_up = Event()

    def progress(*_args):
        waiting.set()

    def lookup(party):
        assert party is prepared_party
        looked_up.set()
        return prior

    def execute(party, received_prior, _progress, *, run_id):
        assert party is prepared_party and received_prior is prior
        return workflow.PartyRunOutcome(run_id, 0.5, 0, False)

    monkeypatch.setattr(runs, "find_prior_party_analyses", lookup)
    monkeypatch.setattr(runs, "run_party_analysis", execute)
    command = (
        "from filelock import FileLock; import sys\n"
        "with FileLock(sys.argv[1]):\n"
        "    print('locked', flush=True)\n"
        "    input()\n"
    )
    with (
        subprocess.Popen(
            [sys.executable, "-c", command, str(tmp_path / "party-analysis.lock")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as holder,
        ThreadPoolExecutor(max_workers=1) as worker,
    ):
        assert holder.stdout.readline().strip() == "locked"
        future = worker.submit(runs.run_serial_party_analysis, prepared_party, progress, run_id="queued")
        try:
            assert waiting.wait(5)
            assert not looked_up.wait(0.2)
        finally:
            holder.stdin.write("\n")
            holder.stdin.flush()
            holder.wait(timeout=5)
        assert future.result(timeout=5).analysis_id == "queued"
    assert looked_up.is_set()


def test_saved_party_run_refreshes_prior_under_original_id(prepared_party, monkeypatch, tmp_path):
    """A queued saved party reloads the specific saved ID before executing."""
    monkeypatch.setattr(runs, "DASH_CACHE_DIR", tmp_path)
    prior = find_prior_party_analyses(prepared_party)
    saved = SimpleNamespace(prepared=prepared_party, prior=prior)
    calls = []

    def load(analysis_id):
        calls.append(analysis_id)
        return saved

    def execute(party, received_prior, _progress, *, run_id):
        assert party is prepared_party and received_prior is prior
        return workflow.PartyRunOutcome("saved-id", 0.5, 0, False)

    monkeypatch.setattr(runs, "load_saved_party_analysis", load)
    monkeypatch.setattr(runs, "find_prior_party_analyses", lambda _: pytest.fail("Unexpected general lookup"))
    monkeypatch.setattr(runs, "run_party_analysis", execute)
    outcome = runs.run_serial_party_analysis(
        prepared_party, lambda *_: None, run_id="refresh", saved_analysis_id="saved-id"
    )
    assert calls == ["saved-id"]
    assert outcome.analysis_id == "saved-id"


def test_saved_party_loads_and_validates_member_selection(prepared_party, stub_calculations, monkeypatch, tmp_path):
    """Load the current result and only its linked members without recomputation."""
    from crit_app_v2.party_analysis.persistence import load as party_load
    from crit_app_v2.player_analysis.persistence import load as player_load

    outcome = workflow.run_party_analysis(
        prepared_party, find_prior_party_analyses(prepared_party), lambda *_: None, run_id="display"
    )
    monkeypatch.setattr(
        party_load, "load_party_analysis_blob", partial(analysis_blobs.load_party_analysis_blob, blob_uri=tmp_path)
    )
    monkeypatch.setattr(
        player_load, "load_rotation_blob", partial(analysis_blobs.load_rotation_blob, blob_uri=tmp_path)
    )
    monkeypatch.setattr(
        player_load, "load_distribution_blob", partial(analysis_blobs.load_distribution_blob, blob_uri=tmp_path)
    )
    stub_calculations.clear()
    assert party_load.load_saved_party_analysis("unknown") is None
    saved = party_load.load_saved_party_analysis(outcome.analysis_id)
    assert saved.prepared.encounter.encounter_id == prepared_party.encounter.encounter_id
    assert saved.prepared.phase_id == prepared_party.phase_id
    assert {entry.player.player_id: entry.stats for entry in saved.prepared.players} == {
        entry.player.player_id: entry.stats for entry in prepared_party.players
    }
    assert saved.result.percentile == pytest.approx(outcome.percentile)
    player_id = saved.prior.players[1].analysis_id
    member = party_load.load_saved_party_member(outcome.analysis_id, player_id)
    assert member.encounter_selection.player.player_id == 1
    with pytest.raises(ValueError, match="does not belong"):
        party_load.load_saved_party_member(outcome.analysis_id, "unknown")
    assert not stub_calculations
    flag_player_recompute(player_id)
    monkeypatch.setattr(
        party_load, "load_party_analysis_blob", lambda *_: pytest.fail("Stale party blobs must not be loaded")
    )
    stale = party_load.load_saved_party_analysis(outcome.analysis_id)
    assert stale.result is None
    assert stale.prior.players[1].needs_recompute
    with pytest.raises(ValueError, match="does not belong"):
        party_load.load_saved_party_member(outcome.analysis_id, player_id)


def test_saved_party_missing_blob_schedules_rebuild(prepared_party, stub_calculations, monkeypatch):
    """A missing party blob requests rebuilding under the existing party ID."""
    from crit_app_v2.party_analysis.persistence import load as party_load

    outcome = workflow.run_party_analysis(
        prepared_party, find_prior_party_analyses(prepared_party), lambda *_: None, run_id="display"
    )

    def missing(_):
        raise FileNotFoundError

    monkeypatch.setattr(party_load, "load_party_analysis_blob", missing)
    saved = party_load.load_saved_party_analysis(outcome.analysis_id)
    assert saved.result is None
    assert saved.prior.needs_recompute
    assert saved.prior.party_analysis_id == outcome.analysis_id
