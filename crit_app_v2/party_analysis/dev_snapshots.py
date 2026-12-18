"""Capture full player rotations for local party analysis development."""

import hashlib
import json
import pickle
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import cast

from crit_app_v2.fflogs_encounters.limit_break import load_limit_break_hits
from crit_app_v2.party_analysis.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.calculation.player_calculation import (
    PlayerCalculation,
    calculate_player_analysis,
)

_FORMAT_VERSION = 1


def _settings(party: PreparedPartyAnalysis) -> dict[str, float]:
    """Use the legacy party sampling grid in total-damage units."""
    action_delta, rotation_delta = {90: (2, 10), 100: (5, 15)}[party.encounter_level]
    return {
        "analysis_time": 1,
        "rotation_step": 20,
        "rotation_delta": rotation_delta,
        "action_delta": action_delta,
    }


def snapshot_path(party: PreparedPartyAnalysis, root: Path) -> Path:
    """Resolve the snapshot path from the unordered party's numerical inputs."""
    encounter = party.encounter
    players = sorted(party.players, key=lambda entry: entry.player.player_id)
    identity = {
        "version": _FORMAT_VERSION,
        "settings": _settings(party),
        "players": [
            {
                "id": entry.player.player_id,
                "job": entry.stats.job.value,
                "stats": entry.stats.build.stats.model_dump(mode="json"),
                "delay": entry.stats.delay,
                "party_bonus": entry.stats.party_bonus,
            }
            for entry in players
        ],
        "pets": {entry.player.player_id: entry.player.pet_ids for entry in players},
        "excluded_enemies": sorted(encounter.excluded_enemy_ids or ()),
        "limit_break_actor": (
            encounter.limit_break.player_id if encounter.limit_break else None
        ),
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return (
        root
        / encounter.encounter_url.report_id
        / str(encounter.fight_id_resolved)
        / str(party.phase_id)
        / digest
    )


def capture_party_snapshot(
    party: PreparedPartyAnalysis,
    root: Path,
    *,
    on_player_saved: Callable[[int], None] | None = None,
) -> tuple[Path, bool]:
    """Save full player results and LB hits, or reuse a completed snapshot.

    Returns
    -------
    tuple[Path, bool]
        Snapshot directory and whether it was reused.

    Raises
    ------
    FFLogsError
        If FFLogs cannot load the required encounter events.
    OSError
        If the snapshot cannot be written or published.
    """
    destination = snapshot_path(party, root)
    if (destination / "manifest.json").is_file():
        return destination, True

    settings = _settings(party)
    players = party.player_analyses()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".capture-", dir=destination.parent) as temporary:
        staging = Path(temporary)
        hits = load_limit_break_hits(party.encounter, party.phase_id)
        with (staging / "limit-break.pkl").open("wb") as file:
            pickle.dump(hits, file, protocol=pickle.HIGHEST_PROTOCOL)
        (staging / "party.json").write_text(
            party.model_dump_json(indent=2), encoding="utf-8"
        )
        for index, prepared in enumerate(players, start=1):
            result = calculate_player_analysis(
                prepared,
                analysis_time=settings["analysis_time"],
                rotation_step=settings["rotation_step"],
                rotation_delta=int(settings["rotation_delta"]),
                action_delta=int(settings["action_delta"]),
                retain_action_moments=True,
            )
            player_id = prepared.player_input.player.player_id
            with (staging / f"player-{player_id}.pkl").open("wb") as file:
                pickle.dump(result, file, protocol=pickle.HIGHEST_PROTOCOL)
            del result
            if on_player_saved is not None:
                on_player_saved(index)
        (staging / "manifest.json").write_text(
            json.dumps(
                {
                    "version": _FORMAT_VERSION,
                    "settings": settings,
                    "retain_action_moments": True,
                    "player_ids": [entry.player.player_id for entry in party.players],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        try:
            staging.rename(destination)
        except OSError:
            if (destination / "manifest.json").is_file():
                return destination, True
            raise
    return destination, False


def load_snapshot_player(directory: Path, player_id: int) -> PlayerCalculation:
    """Read one full calculation from a trusted local development snapshot."""
    with (directory / f"player-{player_id}.pkl").open("rb") as file:
        return cast(PlayerCalculation, pickle.load(file))


@dataclass
class SnapshotRun:
    """Progress tracked in the local development server process."""

    completed: int = 0
    future: Future[tuple[Path, bool]] | None = None

    def player_saved(self, count: int) -> None:
        """Record how many complete player artifacts have been written."""
        self.completed = count


_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="party-snapshot")
_runs: dict[str, SnapshotRun] = {}
_lock = Lock()


def start_snapshot_run(party: PreparedPartyAnalysis, root: Path) -> str:
    """Schedule a local capture and coalesce simultaneous requests for its inputs."""
    path = snapshot_path(party, root)
    key = hashlib.sha256(str(path).encode()).hexdigest()
    with _lock:
        previous = _runs.get(key)
        if previous and previous.future and not previous.future.done():
            return key

        run = SnapshotRun()
        if (path / "manifest.json").is_file():
            run.completed = len(party.players)
            run.future = Future()
            run.future.set_result((path, True))
        else:
            run.future = _executor.submit(
                capture_party_snapshot, party, root, on_player_saved=run.player_saved
            )
        _runs[key] = run
        return key


def get_snapshot_run(key: str) -> SnapshotRun | None:
    """Look up a capture for progress polling on the local development server."""
    with _lock:
        return _runs.get(key)
