"""Validated models used to prepare analysis inputs.

- Prepared: inputs assembled for a calculation, including encounter context,
  selection, and build stats.
- ``PlayerAnalysisInput``: pairs a player with stats that match their job and role.
- ``PreparedPlayerAnalysis``: validates the player's roster membership and
  encounter context, including phase and level.
- ``PreparedPartyAnalysis``: validates encounter context and requires one
  matching player input for each member of the encounter roster.
"""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.dataclasses import dataclass
from pydantic_core import PydanticCustomError

from crit_app_v2.build_providers.models import ValidatedRoleBuild
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer
from crit_app_v2.game_data import JOB_SPECS, Job, Role
from crit_app_v2.game_data.encounters import get_encounter_spec, get_phase_options


class PlayerAnalysisStats(BaseModel):
    """Analysis metadata composed with a validated role build."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    job: Job
    build: ValidatedRoleBuild
    party_bonus: float

    @model_validator(mode="after")
    def validate_build(self) -> "PlayerAnalysisStats":
        """Ensure the selected job matches the validated role build."""
        job_spec = JOB_SPECS[self.job]
        if job_spec.role is not self.build.role:
            raise ValueError(f"{self.job.value} is not a {self.build.role.value} job.")
        return self

    @property
    def role(self) -> Role:
        """Return the role from the validated build."""
        return self.build.role

    @property
    def main_stat_pre_bonus(self) -> int:
        """Return the entered main-stat value before party bonus."""
        return self.build.stats.main_stat

    @property
    def main_stat(self) -> int:
        """Return the main stat after applying the party composition bonus."""
        return int(self.main_stat_pre_bonus * self.party_bonus)

    @property
    def main_stat_type(self) -> str:
        """Return the canonical main-stat identifier for this job."""
        return JOB_SPECS[self.job].main_stat.value

    @property
    def determination(self) -> int:
        """Return the validated Determination value."""
        return self.build.stats.determination

    @property
    def speed_stat(self) -> int:
        """Return the validated role-specific speed-stat value."""
        return self.build.stats.speed_stat

    @property
    def critical_hit(self) -> int:
        """Return the validated Critical Hit value."""
        return self.build.stats.critical_hit

    @property
    def direct_hit(self) -> int:
        """Return the validated Direct Hit value."""
        return self.build.stats.direct_hit

    @property
    def weapon_damage(self) -> int:
        """Return the validated weapon-damage value."""
        return self.build.stats.weapon_damage

    @property
    def tenacity(self) -> int | None:
        """Return validated Tenacity for Tanks, or None for other roles."""
        return self.build.stats.tenacity

    @property
    def secondary_stat_pre_bonus(self) -> int | None:
        """Return the unmodified secondary stat used by the job model."""
        if self.role is Role.TANK:
            return self.build.stats.tenacity
        return None

    @property
    def secondary_stat(self) -> int | None:
        """Return Tenacity without a party bonus when it applies."""
        return self.secondary_stat_pre_bonus

    @property
    def secondary_stat_type(self) -> str | None:
        """Return the secondary-stat name used by the selected role."""
        if self.role is Role.TANK:
            return "tenacity"
        return None

    @property
    def delay(self) -> float:
        """Return the weapon delay from canonical job reference data."""
        return JOB_SPECS[self.job].weapon_delay


@dataclass(frozen=True)
class PlayerAnalysisInput:
    """Pair an encounter player with that player's validated analysis stats."""

    player: EncounterPlayer
    stats: PlayerAnalysisStats

    def __post_init__(self) -> None:
        """Require the player's job and role to agree with the build."""
        if (
            self.player.job is not self.stats.job
            or self.player.role is not self.stats.role
        ):
            raise ValueError("The selected player's job and role must match the stats.")


def _validate_encounter_context(
    encounter: Encounter, phase_id: int, encounter_level: int, *, party: bool
) -> None:
    """Check encounter support, level, and phase for an analysis context."""
    spec = get_encounter_spec(encounter.encounter_id)
    if spec is None or not (
        spec.party_analyzeable if party else spec.player_analyzeable
    ):
        raise PydanticCustomError(
            "unsupported_encounter", "The encounter is not supported for this analysis."
        )
    if encounter_level != spec.level:
        raise ValueError("The encounter level does not match the encounter.")
    if phase_id not in {
        option.value
        for option in get_phase_options(
            encounter.encounter_id, encounter.last_phase_index
        )
    }:
        raise PydanticCustomError(
            "unavailable_phase",
            "The selected phase is not available for this encounter.",
        )


class PreparedPlayerAnalysis(BaseModel):
    """Validated encounter context and player input ready for analysis."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    encounter: Encounter
    player_input: PlayerAnalysisInput
    phase_id: int = Field(ge=0)
    encounter_level: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_selection(self) -> "PreparedPlayerAnalysis":
        """Check the encounter context and player membership."""
        _validate_encounter_context(
            self.encounter, self.phase_id, self.encounter_level, party=False
        )
        if self.player_input.player not in self.encounter.players:
            raise ValueError("The selected player is not part of this encounter.")
        return self


class PreparedPartyAnalysis(BaseModel):
    """Validated encounter context and one build for each roster player."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    encounter: Encounter
    phase_id: int = Field(ge=0)
    encounter_level: int = Field(gt=0)
    players: tuple[PlayerAnalysisInput, ...]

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
