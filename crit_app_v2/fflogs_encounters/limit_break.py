"""Load landed Limit Break damage for a trusted FFLogs fight or phase."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, FiniteFloat

from crit_app_v2.fflogs_encounters.client import query_report
from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.fflogs_encounters.models import Encounter

_QUERY = (Path(__file__).parent / "queries" / "LimitBreakEvents.gql").read_text(
    encoding="utf-8"
)


@dataclass(frozen=True)
class LimitBreakHit:
    """One landed hit with an absolute impact timestamp and effective damage."""

    timestamp_ms: float
    target_id: int
    damage: int


def total_limit_break_damage(
    hits: tuple[LimitBreakHit, ...], *, cutoff_timestamp_ms: float | None = None
) -> int:
    """Sum effective damage through an inclusive cutoff, if one is supplied."""
    return sum(
        hit.damage
        for hit in hits
        if cutoff_timestamp_ms is None or hit.timestamp_ms <= cutoff_timestamp_ms
    )


class _PhaseTransition(BaseModel):
    """Report-relative start of one phase."""

    id: int
    start_time: FiniteFloat = Field(alias="startTime")


class _FightTiming(BaseModel):
    """Report-relative bounds of the fight and its phases."""

    start_time: FiniteFloat = Field(alias="startTime")
    end_time: FiniteFloat = Field(alias="endTime")
    transitions: list[_PhaseTransition] | None = Field(
        default=None, alias="phaseTransitions"
    )

    def window(self, phase_id: int) -> tuple[float, float, bool]:
        """Return bounds and whether the end timestamp belongs to the window."""
        if self.start_time >= self.end_time:
            raise ValueError("Invalid fight bounds.")
        if phase_id == 0:
            return self.start_time, self.end_time, True

        transitions = self.transitions or []
        starts = {phase.id: phase.start_time for phase in transitions}
        if phase_id not in starts or len(starts) != len(transitions):
            raise ValueError("Missing or ambiguous phase transition.")
        start = starts[phase_id]
        next_start = starts.get(phase_id + 1)
        if next_start is None and any(index > phase_id for index in starts):
            raise ValueError("Missing next phase transition.")
        end = self.end_time if next_start is None else next_start
        if not self.start_time <= start < end <= self.end_time:
            raise ValueError("Invalid phase bounds.")
        return start, end, next_start is None


class _DamageEvent(BaseModel):
    """Fields from a landed damage event used by party analysis."""

    timestamp: FiniteFloat = Field(strict=True, ge=0)
    target_id: int = Field(alias="targetID", strict=True, gt=0)
    amount: int = Field(strict=True, ge=0)


class _EventPage(BaseModel):
    """Raw event page and continuation cursor."""

    data: list[dict[str, object]]
    next_timestamp: FiniteFloat | None = Field(alias="nextPageTimestamp")


class _ReportPage(BaseModel):
    """Fight timing and Limit Break event data returned by FFLogs."""

    start_time: FiniteFloat = Field(alias="startTime")
    fights: tuple[_FightTiming]
    events: _EventPage


def load_limit_break_hits(
    encounter: Encounter, phase_id: int
) -> tuple[LimitBreakHit, ...]:
    """Fetch eligible landed hits using the trusted actor and enemy exclusions.

    Parameters
    ----------
    encounter
        Trusted encounter with the resolved fight and Limit Break actor.
    phase_id
        Validated phase ID, or zero for the whole fight.

    Returns
    -------
    tuple[LimitBreakHit, ...]
        Landed hits in timestamp order. An absent actor or an empty selection
        yields no hits.

    Raises
    ------
    FFLogsError
        If FFLogs cannot complete the query or returns invalid timing, events,
        or pagination.
    """
    if encounter.limit_break is None:
        return ()

    hits: list[LimitBreakHit] = []
    excluded = set(encounter.excluded_enemy_ids or ())
    cursor: float | None = None
    try:
        while True:
            page = _ReportPage.model_validate(
                query_report(
                    _QUERY,
                    variables={
                        "code": encounter.encounter_url.report_id,
                        "id": [encounter.fight_id_resolved],
                        "limitBreakID": encounter.limit_break.player_id,
                        "startTime": cursor,
                    },
                    operation_name="LimitBreakDamage",
                )
            )
            (fight,) = page.fights
            start, end, include_end = fight.window(phase_id)
            for raw in page.events.data:
                if raw.get("type") != "damage":
                    continue
                event = _DamageEvent.model_validate(raw)
                if event.target_id in excluded or not (
                    start <= event.timestamp < end
                    or (include_end and event.timestamp == end)
                ):
                    continue
                hits.append(
                    LimitBreakHit(
                        page.start_time + event.timestamp,
                        event.target_id,
                        event.amount,
                    )
                )

            next_timestamp = page.events.next_timestamp
            if next_timestamp is None:
                break
            if not fight.start_time <= next_timestamp <= fight.end_time or (
                cursor is not None and next_timestamp <= cursor
            ):
                raise ValueError(
                    "Limit Break event cursor did not advance within the fight."
                )
            cursor = next_timestamp
    except ValueError as error:
        raise FFLogsError(
            FFLogsErrorCategory.UNEXPECTED_RESPONSE,
            detail=f"Invalid Limit Break data: {error}",
        ) from error

    return tuple(sorted(hits, key=lambda hit: hit.timestamp_ms))
