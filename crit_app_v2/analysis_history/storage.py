"""Convert a ``HistoryLibrary`` to and from its browser-store representation."""

from typing import Any

from pydantic import ValidationError

from crit_app_v2.analysis_history.models import HistoryLibrary, HistoryRecord


def history_to_storage(library: HistoryLibrary) -> list[dict[str, Any]]:
    """Serialize a library for a ``dcc.Store``.

    Returns
    -------
    list[dict[str, Any]]
        JSON-compatible records that ``history_from_storage`` accepts.
    """
    return [record.model_dump(mode="json") for record in library.records]


def history_from_storage(data: object) -> HistoryLibrary:
    """Validate stored data as a library.

    Parameters
    ----------
    data
        Value read from the browser store; may be missing or corrupted.
        Invalid or duplicate records are dropped rather than failing the load.

    Returns
    -------
    HistoryLibrary
        The valid records; empty when ``data`` is absent or not a list.
    """
    if not isinstance(data, list):
        return HistoryLibrary()
    library = HistoryLibrary()
    for raw in data:
        try:
            library = library.upsert(HistoryRecord.model_validate(raw))
        except ValidationError:
            continue
    return library
