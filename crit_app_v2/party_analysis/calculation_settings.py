"""Shared sampling settings for full and clipped party player rotations."""

from typing import Literal

from crit_app_v2.player_analysis.calculation.calculation_settings import (
    RotationCalculationSettings,
)


class PartyCalculationSettings(RotationCalculationSettings):
    """Arguments shared by player rotation calculations in total-damage units."""

    analysis_time: Literal[1]


def party_calculation_settings(encounter_level: int) -> PartyCalculationSettings:
    """Return the party damage grid and discretization for an encounter level."""
    action_delta, rotation_delta = {90: (2, 10), 100: (5, 15)}[encounter_level]
    return {
        "analysis_time": 1,
        "rotation_step": 20,
        "rotation_delta": rotation_delta,
        "action_delta": action_delta,
    }
