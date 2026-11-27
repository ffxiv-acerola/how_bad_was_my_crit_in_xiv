"""Models for the browser-local history of completed analyses."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnalysisScope(StrEnum):
    """Kind of analysis a history record points to."""

    PLAYER = "Player Analysis"
    PARTY = "Party Analysis"


class Hierarchy(StrEnum):
    """Relationship of a party-analysis record to its parent or children."""

    PARENT = "Parent"
    CHILD = "Child"


class HistoryRecord(BaseModel):
    """One completed analysis remembered by the browser.

    Attributes
    ----------
    analysis_id
        Identifier of the saved analysis.
    scope
        Whether the record is a player or party analysis.
    analysis_datetime
        When the analysis was run.
    log_datetime
        When the analyzed fight took place.
    encounter_short_name
        Short encounter label, including a phase suffix when applicable.
    kill_time
        Analyzed fight duration in seconds.
    job
        Lowercase job abbreviation, matching the job-icon font glyph.
    player_name
        Analyzed character name; empty for party analyses.
    percentile
        Analysis result as a fraction between 0 and 1.
    hierarchy
        Party-analysis relationship, ``None`` for player analyses.
    hierarchy_id
        Identifier of the related party analysis, if any.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    analysis_id: str = Field(min_length=1)
    scope: AnalysisScope
    analysis_datetime: datetime
    log_datetime: datetime
    encounter_short_name: str
    kill_time: float = Field(ge=0, allow_inf_nan=False)
    job: str
    player_name: str
    percentile: float = Field(ge=0, le=1, allow_inf_nan=False)
    hierarchy: Hierarchy | None = None
    hierarchy_id: str | None = None

    @model_validator(mode="after")
    def _player_analyses_have_no_hierarchy(self) -> "HistoryRecord":
        """Reject hierarchy information on player analyses."""
        if self.scope is AnalysisScope.PLAYER and (
            self.hierarchy is not None or self.hierarchy_id is not None
        ):
            raise ValueError("Player analyses cannot have a hierarchy.")
        return self

    @property
    def key(self) -> tuple[str, Hierarchy | None]:
        """Identity used to replace a record when an analysis is re-recorded."""
        return (self.analysis_id, self.hierarchy)


class HistoryLibrary(BaseModel):
    """Immutable collection of history records with unique keys."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    records: tuple[HistoryRecord, ...] = ()

    @model_validator(mode="after")
    def _keys_are_unique(self) -> "HistoryLibrary":
        """Reject duplicate ``(analysis_id, hierarchy)`` keys."""
        keys = [record.key for record in self.records]
        if len(keys) != len(set(keys)):
            raise ValueError("History records must have unique keys.")
        return self

    def upsert(
        self, record: HistoryRecord, preserve_analysis_datetime: bool = False
    ) -> "HistoryLibrary":
        """Return a library with ``record`` added or replacing its match.

        Parameters
        ----------
        record
            Record to add.
        preserve_analysis_datetime
            Keep the existing record's analysis time when replacing.
        """
        existing = next((r for r in self.records if r.key == record.key), None)
        if existing is not None and preserve_analysis_datetime:
            record = record.model_copy(
                update={"analysis_datetime": existing.analysis_datetime}
            )
        kept = tuple(r for r in self.records if r.key != record.key)
        return HistoryLibrary(records=(*kept, record))

    def merge(self, other: "HistoryLibrary") -> "HistoryLibrary":
        """Return the union with this library's record winning key conflicts."""
        own_keys = {record.key for record in self.records}
        extra = tuple(r for r in other.records if r.key not in own_keys)
        return HistoryLibrary(records=(*self.records, *extra))

    def newest_first(self) -> tuple[HistoryRecord, ...]:
        """Return records ordered by analysis time, newest first."""
        return tuple(
            sorted(self.records, key=lambda r: r.analysis_datetime, reverse=True)
        )
