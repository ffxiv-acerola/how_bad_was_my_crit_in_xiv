"""Resolve whole-fight kill-time windows from completed player rotations."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from numbers import Real
from typing import Protocol

import pandas as pd

from crit_app_v2.game_data.encounters import ENCOUNTER_PHASES
from crit_app_v2.party_analysis.models import PreparedPartyAnalysis

# Shortened fight durations in seconds, shared by clipping and result generation.
KILL_TIME_CLIPS_SECONDS = (2.5, 5.0, 7.5, 10.0)


class RotationTiming(Protocol):
    """Rotation attributes needed to resolve a shared damage endpoint."""

    fight_end_time: float
    kill: bool
    phase_information: list[dict[str, int]] | None
    actions_df: pd.DataFrame


@dataclass(frozen=True)
class KillTimeWindow:
    """Whole-fight endpoint and its offset from the FFLogs end, in milliseconds."""

    end_timestamp_ms: float
    offset_seconds: float

    def cutoff_timestamp_ms(self, seconds_shortened: float) -> float:
        """Return the shared event cutoff for a shortened fight, in milliseconds."""
        if not isfinite(seconds_shortened) or seconds_shortened <= 0:
            raise ValueError("The shortened duration must be a positive finite value.")
        return self.end_timestamp_ms - seconds_shortened * 1000


def resolve_kill_time_window(
    party: PreparedPartyAnalysis, rotations: Sequence[RotationTiming]
) -> KillTimeWindow | None:
    """Resolve the clipping endpoint after calculating full player rotations.

    Phase analyses have no kill-time analysis. For whole fights, FRU wipes
    reaching phase 5 use the latest player action as an estimated damage
    endpoint to account for the trailing cutscene. Other fights use their
    recorded end. Rotation action and end timestamps use absolute milliseconds.

    Parameters
    ----------
    party
        Validated party inputs, including the encounter and selected phase.
    rotations
        Completed player rotation tables for the same whole fight.

    Returns
    -------
    KillTimeWindow or None
        The common clipping endpoint, or None for a phase analysis.

    Raises
    ------
    ValueError
        If timing or FRU phase data cannot determine a reliable endpoint.
    """
    if not party.perform_kill_time_analysis:
        return None
    if not rotations:
        raise ValueError("At least one player rotation is required.")
    end = rotations[0].fight_end_time
    if not isfinite(end) or any(
        rotation.fight_end_time != end for rotation in rotations
    ):
        raise ValueError("Player rotations must have the same finite fight end.")

    first = rotations[0]
    phase_spec = ENCOUNTER_PHASES.get(party.encounter.encounter_id)
    offset_phase = phase_spec.wipe_end_offset_phase if phase_spec else None
    if offset_phase is None or first.kill:
        return KillTimeWindow(end, 0.0)
    if not first.phase_information:
        raise ValueError("Phase information is required for this non-kill.")
    try:
        last_phase = max(phase["id"] for phase in first.phase_information)
    except (KeyError, TypeError) as error:
        raise ValueError("Phase information is invalid.") from error
    if last_phase != offset_phase:
        return KillTimeWindow(end, 0.0)

    timestamps: list[float] = []
    for rotation in rotations:
        if "timestamp" not in rotation.actions_df.columns:
            raise ValueError("Player actions must include timestamps.")
        for value in rotation.actions_df["timestamp"]:
            if not isinstance(value, Real):
                raise ValueError(
                    "Player action timestamps must be finite and within the fight."
                )
            timestamp = float(value)
            if not isfinite(timestamp) or timestamp > end:
                raise ValueError(
                    "Player action timestamps must be finite and within the fight."
                )
            timestamps.append(timestamp)
    if not timestamps:
        raise ValueError("At least one player action is required for the offset.")
    last_action = max(timestamps)
    return KillTimeWindow(last_action, (end - last_action) / 1000)
