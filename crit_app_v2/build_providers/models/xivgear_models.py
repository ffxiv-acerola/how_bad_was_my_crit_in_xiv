"""Validated XIVGear responses and normalized loaded builds."""

from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

from crit_app_v2.build_providers.models.models import (
    BuildProvider,
    BuildUrl,
    RoleBuildStatsModel,
)
from crit_app_v2.game_data.jobs import JOB_SPECS, Job
from crit_app_v2.game_data.roles import ROLE_SPECS, Role
from crit_app_v2.game_data.stats import MAIN_STAT_SPEC, SPEED_STAT_SPEC

_JOB_ADAPTER = TypeAdapter(Job)
_COMPUTED_STATS_ADAPTER = TypeAdapter(dict[str, object])
_WEAPON_DAMAGE_STAT_BY_ROLE = {
    Role.TANK: "wdPhys",
    Role.HEALER: "wdMag",
    Role.MELEE: "wdPhys",
    Role.PHYSICAL_RANGED: "wdPhys",
    Role.MAGICAL_RANGED: "wdMag",
}


class XivGearComputedStats(BaseModel):
    """The job and normalized stats consumed from a XIVGear set."""

    job: Job
    stats: RoleBuildStatsModel

    @model_validator(mode="before")
    @classmethod
    def select_required_stats(cls, data: object) -> object:
        """Select only the fields applicable to the response job and role."""
        values = _COMPUTED_STATS_ADAPTER.validate_python(data)
        job = _JOB_ADAPTER.validate_python(values.get("job"))
        job_spec = JOB_SPECS[job]
        role_spec = ROLE_SPECS[job_spec.role]
        return {
            "job": job,
            "stats": {
                "main_stat": values.get(
                    MAIN_STAT_SPEC[job_spec.main_stat].xivgear_name
                ),
                "determination": values.get("determination"),
                "speed_stat": values.get(
                    SPEED_STAT_SPEC[role_spec.speed_stat].xivgear_name
                ),
                "critical_hit": values.get("crit"),
                "direct_hit": values.get("dhit"),
                "weapon_damage": values.get(_WEAPON_DAMAGE_STAT_BY_ROLE[job_spec.role]),
                "tenacity": values.get("tenacity")
                if role_spec.requires_tenacity
                else None,
            },
        }

    @model_validator(mode="after")
    def require_tank_tenacity(self) -> Self:
        """Require Tenacity when the selected job uses it."""
        if ROLE_SPECS[JOB_SPECS[self.job].role].requires_tenacity:
            if self.stats.tenacity is None:
                raise ValueError("XIVGear tank stats must include Tenacity.")
        return self


class XivGearSeparator(BaseModel):
    """A separator in a XIVGear sheet, which has no required build data."""

    is_separator: Literal[True] = Field(validation_alias="isSeparator")


class XivGearSet(BaseModel):
    """The consumed fields of one usable XIVGear set."""

    is_separator: Literal[False] = Field(default=False, validation_alias="isSeparator")
    name: str
    computed_stats: XivGearComputedStats = Field(validation_alias="computedStats")

    @field_validator("is_separator", mode="before")
    @classmethod
    def null_is_not_separator(cls, value: object) -> object:
        """Treat a null separator flag like an absent flag."""
        return False if value is None else value


class XivGearResponse(BaseModel):
    """The consumed subset of a XIVGear sheet, including separator positions."""

    sets: list[XivGearSeparator | XivGearSet]


class LoadedXivGearSet(BaseModel):
    """Normalized stats and name for one entry in an XIVGear response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    response_index: int = Field(ge=0)
    build_name: str
    build_stats: RoleBuildStatsModel


class LoadedXivGearBuild(BaseModel):
    """Normalized data loaded from an XIVGear sheet or set URL."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    build_provider: Literal[BuildProvider.XIV_GEAR] = BuildProvider.XIV_GEAR
    build_url: BuildUrl
    build_index: int | None = Field(default=None, ge=0)
    build_role: Role
    sets: list[LoadedXivGearSet]
