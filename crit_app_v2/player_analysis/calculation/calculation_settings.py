"""Sampling settings for player rotation calculations."""

from typing import TypedDict


class RotationCalculationSettings(TypedDict):
    """Discretization and PDF sampling arguments shared by rotation analyses."""

    rotation_step: float
    rotation_delta: int
    action_delta: int


def player_calculation_settings(encounter_level: int) -> RotationCalculationSettings:
    """Return the active-time DPS sampling settings for an encounter level."""
    # Finer action grids reduce cumulative bias from discretizing individual hits.
    action_delta, rotation_delta = {90: (1, 20), 100: (3, 30)}[encounter_level]
    return {
        "rotation_step": 0.5,
        "rotation_delta": rotation_delta,
        "action_delta": action_delta,
    }
