"""Read the legacy ``analysis-history`` browser store without modifying it."""

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from crit_app_v2.analysis_history.models import HistoryLibrary, HistoryRecord

_KILL_TIME = re.compile(r"^(\d+):(\d{2})\.(\d{1,3})$")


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


def _parse_kill_time(value: object) -> float:
    """Convert a legacy ``mm:ss.mmm`` string to seconds.

    Raises
    ------
    ValueError
        If the value is not in the legacy format.
    """
    match = _KILL_TIME.match(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("Unrecognized kill time.")
    minutes, seconds, fraction = match.groups()
    return int(minutes) * 60 + int(seconds) + int(fraction.ljust(3, "0")) / 1000


def _convert_record(raw: dict[str, Any]) -> HistoryRecord:
    """Convert one legacy store entry to a ``HistoryRecord``.

    Raises
    ------
    ValueError
        If the entry cannot be converted.
    """
    return HistoryRecord.model_validate(
        {
            "analysis_id": raw.get("analysis_id"),
            "scope": raw.get("analysis_scope"),
            "analysis_datetime": raw.get("analysis_datetime"),
            "log_datetime": raw.get("log_datetime"),
            "encounter_short_name": raw.get("encounter_short_name") or "",
            "kill_time": _parse_kill_time(raw.get("kill_time")),
            "job": raw.get("job") or "",
            "player_name": raw.get("player_name") or "",
            "percentile": raw.get("analysis_percentile"),
            "hierarchy": raw.get("hierarchy"),
            "hierarchy_id": raw.get("hierarchy_id"),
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
        return LegacyHistoryResult(HistoryLibrary(), 0)
    library = HistoryLibrary()
    skipped = 0
    for raw in data:
        try:
            if not isinstance(raw, dict):
                raise ValueError("Legacy history entry is not a mapping.")
            record = _convert_record(raw)
        except (ValidationError, ValueError):
            skipped += 1
            continue
        library = library.upsert(record)
    return LegacyHistoryResult(library, skipped)
