"""Models for the browser-local history of completed analyses."""

from datetime import UTC, datetime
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
    party_size
        Number of players in a completed party, if recorded.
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
    party_size: int | None = Field(default=None, ge=4, le=8)

    @model_validator(mode="after")
    def _validate_party_metadata(self) -> "HistoryRecord":
        """Limit party metadata to the appropriate history records."""
        if self.scope is AnalysisScope.PLAYER and (
            self.hierarchy is not None
            or self.hierarchy_id is not None
            or self.party_size is not None
        ):
            raise ValueError("Player analyses cannot have party metadata.")
        if self.hierarchy is Hierarchy.CHILD and self.party_size is not None:
            raise ValueError("Only a party analysis can have a party size.")
        return self

    @property
    def key(self) -> tuple[str, AnalysisScope, str | None]:
        """Identity used to replace a record when an analysis is re-recorded."""
        if self.hierarchy is Hierarchy.CHILD:
            return (self.analysis_id, self.scope, self.hierarchy_id or "")
        return (self.analysis_id, self.scope, None)


class HistoryLibrary(BaseModel):
    """Immutable collection of history records with unique keys."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    records: tuple[HistoryRecord, ...] = ()

    @model_validator(mode="after")
    def _keys_are_unique(self) -> "HistoryLibrary":
        """Reject duplicate analysis identities, including legacy parent records."""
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
            sorted(
                self.records,
                key=lambda record: record.analysis_datetime
                if record.analysis_datetime.tzinfo is not None
                else record.analysis_datetime.replace(tzinfo=UTC),
                reverse=True,
            )
        )
