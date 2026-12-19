"""Validated inputs for party analysis."""

from collections.abc import Sequence
from typing import ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from crit_app_v2.fflogs_encounters.models import Encounter
from crit_app_v2.player_analysis.preparation.models import (
    PlayerAnalysisInput,
    PreparedPlayerAnalysis,
    _validate_encounter_context,
)


class RotationTiming(Protocol):
    """Shared fight metadata supplied by completed player rotations."""

    fight_end_time: float
    kill: bool


class PreparedPartyAnalysis(BaseModel):
    """Validated encounter context and one build for each roster player."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    encounter: Encounter
    phase_id: int = Field(ge=0)
    encounter_level: int = Field(gt=0)
    players: tuple[PlayerAnalysisInput, ...]

    def perform_kill_time_analysis(self, rotations: Sequence[RotationTiming]) -> bool:
        """Allow kill-time analysis for whole-fight kills using rotation metadata."""
        if self.phase_id != 0:
            return False
        if not rotations:
            raise ValueError("At least one player rotation is required.")
        kill = rotations[0].kill
        if any(rotation.kill != kill for rotation in rotations):
            raise ValueError("Player rotations must agree on the kill outcome.")
        return kill

    def player_analyses(self) -> tuple[PreparedPlayerAnalysis, ...]:
        """Build each player's analysis using this party's encounter context.

        Returns
        -------
        tuple[PreparedPlayerAnalysis, ...]
            Player inputs in party order, with the shared encounter, phase, and level.

        Raises
        ------
        pydantic.ValidationError
            If the encounter is not supported for player analysis.
        """
        return tuple(
            PreparedPlayerAnalysis(
                encounter=self.encounter,
                phase_id=self.phase_id,
                encounter_level=self.encounter_level,
                player_input=player,
            )
            for player in self.players
        )

    @model_validator(mode="after")
    def validate_party(self) -> "PreparedPartyAnalysis":
        """Require an unambiguous roster and exactly one matching input per player."""
        _validate_encounter_context(
            self.encounter, self.phase_id, self.encounter_level, party=True
        )
        roster = self.encounter.players
        roster_ids = [player.player_id for player in roster]
        input_ids = [entry.player.player_id for entry in self.players]
        if not roster or len(set(roster_ids)) != len(roster_ids):
            raise ValueError("The encounter roster must contain unique players.")
        if len(set(input_ids)) != len(input_ids) or set(input_ids) != set(roster_ids):
            raise ValueError(
                "Party inputs must include every encounter player exactly once."
            )
        for entry in self.players:
            if entry.player not in roster:
                raise ValueError("A party player does not match the encounter roster.")
        return self
