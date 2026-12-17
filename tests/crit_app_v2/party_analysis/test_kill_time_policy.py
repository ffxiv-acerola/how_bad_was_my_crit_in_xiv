"""Tests for whole-fight kill-time timing policy."""

from dataclasses import dataclass
from types import SimpleNamespace

import pandas as pd
import pytest

from crit_app_v2.party_analysis.kill_time import resolve_kill_time_window


@dataclass
class Rotation:
    """Minimal rotation timing and actions for policy tests."""

    fight_end_time: float
    kill: bool
    phase_information: list[dict[str, int]] | None
    actions_df: pd.DataFrame


def rotation(*timestamps, end=100_000, kill=False, phases=None):
    """Build a rotation with the given absolute action timestamps."""
    return Rotation(end, kill, phases, pd.DataFrame({"timestamp": list(timestamps)}))


def party(encounter_id=1079, phase_id=0):
    """Provide the prepared encounter and eligibility used by timing."""
    return SimpleNamespace(
        encounter=SimpleNamespace(encounter_id=encounter_id),
        perform_kill_time_analysis=phase_id == 0,
    )


def test_phase_analysis_does_not_require_rotations():
    """Phase results omit kill-time analysis without examining rotation data."""
    assert resolve_kill_time_window(party(1079, 2), ()) is None


@pytest.mark.parametrize(
    ("encounter_id", "kill", "phases", "expected_end"),
    [
        (100, False, None, 100_000),
        (1079, True, [{"id": 5}], 100_000),
        (1079, False, [{"id": 4}], 100_000),
        (1079, False, [{"id": 5}], 95_000),
    ],
    ids=["ordinary", "fru-kill", "fru-earlier-phase", "fru-phase-five-wipe"],
)
def test_whole_fight_endpoint_policy(encounter_id, kill, phases, expected_end):
    """Only a phase-five FRU wipe shifts the endpoint to the last party action."""
    rotations = (
        rotation(94_000, 90_000, kill=kill, phases=phases),
        rotation(95_000, 91_000, kill=kill, phases=phases),
    )
    window = resolve_kill_time_window(
        party(encounter_id),
        rotations,
    )
    assert window is not None
    assert window.end_timestamp_ms == expected_end
    assert window.cutoff_timestamp_ms(2.5) == expected_end - 2500
    assert window.offset_seconds == (100_000 - expected_end) / 1000


def test_empty_player_actions_are_ignored_if_other_players_have_actions():
    """The latest available party action determines the offset."""
    phases = [{"id": 5}]
    window = resolve_kill_time_window(
        party(),
        (rotation(phases=phases), rotation(90_000, phases=phases)),
    )
    assert window is not None
    assert window.end_timestamp_ms == 90_000


@pytest.mark.parametrize(
    "rotations",
    [
        (),
        (rotation(90_000), rotation(90_000, end=99_000)),
        (rotation(90_000, phases=None),),
        (rotation(phases=[{"id": 5}]),),
        (rotation(101_000, phases=[{"id": 5}]),),
        (rotation(float("nan"), phases=[{"id": 5}]),),
    ],
    ids=["no-rotations", "inconsistent-end", "missing-phases", "no-actions", "action-after-end", "invalid-timestamp"],
)
def test_invalid_timing_is_rejected(rotations):
    """Reject timing data that cannot yield a reliable whole-fight endpoint."""
    with pytest.raises(ValueError):
        resolve_kill_time_window(party(), rotations)
