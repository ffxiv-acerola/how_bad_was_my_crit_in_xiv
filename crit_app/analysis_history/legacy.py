"""Read the legacy ``analysis-history`` browser store without modifying it."""

import re
from dataclasses import dataclass
from math import isfinite
from typing import Any

from pydantic import ValidationError

from crit_app.analysis_history.models import (
    AnalysisScope,
    Hierarchy,
    HistoryLibrary,
    HistoryRecord,
)

_KILL_TIME = re.compile(r"^(\d+):(\d{2})(?:\.(\d{1,3}|1000))?$")


@dataclass(frozen=True)
class LegacyHistoryResult:
    """Outcome of reading the legacy history store.

    Attributes
    ----------
    library
        Records that could be converted.
    skipped
        Number of legacy entries that were malformed and ignored.
    """

    library: HistoryLibrary
    skipped: int
    unreadable: bool = False


def _parse_kill_time(value: object) -> float:
    """Convert legacy kill times, allowing omitted milliseconds and rounding rollover.

    Raises
    ------
    ValueError
        If the value is not in the legacy format.
    """
    match = _KILL_TIME.match(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("Unrecognized kill time.")
    minutes, seconds, fraction = match.groups()
    milliseconds = int((fraction or "0").ljust(3, "0"))
    return int(minutes) * 60 + int(seconds) + milliseconds / 1000


def _convert_record(raw: dict[str, Any]) -> HistoryRecord:
    """Convert one legacy store entry to a ``HistoryRecord``.

    Raises
    ------
    ValueError
        If the entry cannot be converted.
    """
    raw_scope = raw.get("analysis_scope")
    scope = next(
        (
            value
            for value in AnalysisScope
            if isinstance(raw_scope, str)
            and value.value.casefold() == raw_scope.strip().casefold()
        ),
        None,
    )
    if scope is None:
        raise ValueError("Unknown analysis scope.")
    hierarchy = raw.get("hierarchy") or None
    hierarchy_id = raw.get("hierarchy_id") or None
    # Older party histories stored individual player links as child records.
    # Keep those links accessible even when their original party is unavailable.
    if hierarchy == Hierarchy.CHILD or scope is AnalysisScope.PLAYER:
        scope = AnalysisScope.PLAYER
        hierarchy = hierarchy_id = None

    percentile = float(raw.get("analysis_percentile"))
    if not isfinite(percentile):
        raise ValueError("Invalid analysis percentile.")
    return HistoryRecord.model_validate(
        {
            "analysis_id": raw.get("analysis_id"),
            "scope": scope,
            "analysis_datetime": raw.get("analysis_datetime"),
            "log_datetime": raw.get("log_datetime"),
            "encounter_short_name": raw.get("encounter_short_name") or "",
            "kill_time": _parse_kill_time(raw.get("kill_time")),
            "job": raw.get("job") or "",
            "player_name": raw.get("player_name") or "",
            # V1 integrated sampled PDFs without clamping their CDF.
            "percentile": min(max(percentile, 0.0), 1.0),
            "hierarchy": hierarchy,
            "hierarchy_id": hierarchy_id,
        }
    )


def read_legacy_history(data: object) -> LegacyHistoryResult:
    """Convert the legacy history store value to a library.

    Parameters
    ----------
    data
        Value of the legacy ``analysis-history`` store; may be missing or
        corrupted. Malformed entries and duplicate keys are skipped.

    Returns
    -------
    LegacyHistoryResult
        The convertible records and the number of skipped entries.
    """
    if not isinstance(data, list):
        return LegacyHistoryResult(HistoryLibrary(), 0, unreadable=data is not None)
    records: dict[tuple[str, AnalysisScope, str | None], HistoryRecord] = {}
    skipped = 0
    for raw in data:
        try:
            if not isinstance(raw, dict):
                raise ValueError("Legacy history entry is not a mapping.")
            record = _convert_record(raw)
        except (ValidationError, ValueError, TypeError, OverflowError):
            skipped += 1
            continue
        records.pop(record.key, None)
        records[record.key] = record
    return LegacyHistoryResult(HistoryLibrary(records=tuple(records.values())), skipped)
