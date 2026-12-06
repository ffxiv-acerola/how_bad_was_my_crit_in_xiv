"""Convert a ``GearsetLibrary`` to and from its browser-store representation."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from crit_app_v2.gearsets.models import (
    MAX_SAVED_GEARSETS,
    GearsetLibrary,
    SavedGearset,
)


def library_to_storage(library: GearsetLibrary) -> dict[str, Any]:
    """Serialize a library for a ``dcc.Store``.

    Parameters
    ----------
    library
        Library to serialize.

    Returns
    -------
    dict[str, Any]
        JSON-compatible data that ``load_library_from_storage`` accepts.
    """
    return library.model_dump(mode="json")


@dataclass(frozen=True)
class LibraryLoadResult:
    """Outcome of tolerantly reading stored library data.

    Parameters
    ----------
    library
        Library holding every stored gearset that is still valid.
    skipped
        Number of stored gearsets dropped because they are no longer valid
        (for example, a stat range changed) or exceed the size limit.
    unreadable
        ``True`` when the data was absent, corrupted, or of an unsupported
        version; ``library`` is then empty.
    """

    library: GearsetLibrary
    skipped: int = 0
    unreadable: bool = False


def load_library_from_storage(data: object) -> LibraryLoadResult:
    """Read stored data, keeping valid gearsets and dropping invalid ones.

    One unusable gearset does not discard the rest of the library. A default
    that no longer resolves is cleared.

    Parameters
    ----------
    data
        Value read from the browser store; may be missing or corrupted.

    Returns
    -------
    LibraryLoadResult
        The valid gearsets and the number skipped; an empty library flagged
        ``unreadable`` when ``data`` is absent or is not a library of a
        supported version.
    """
    unreadable = LibraryLoadResult(GearsetLibrary(), unreadable=True)
    if not isinstance(data, Mapping) or data.get("version", 1) != 1:
        return unreadable
    records = data.get("gearsets", [])
    if not isinstance(records, list):
        return unreadable

    gearsets: list[SavedGearset] = []
    seen_ids: set[str] = set()
    skipped = 0
    for record in records:
        try:
            gearset = SavedGearset.model_validate(record)
        except ValidationError:
            skipped += 1
            continue
        if gearset.id in seen_ids or len(gearsets) >= MAX_SAVED_GEARSETS:
            skipped += 1
            continue
        seen_ids.add(gearset.id)
        gearsets.append(gearset)

    raw_default = data.get("default_id")
    default_id = raw_default if isinstance(raw_default, str) else None
    if default_id not in seen_ids:
        default_id = None
    return LibraryLoadResult(
        GearsetLibrary(gearsets=tuple(gearsets), default_id=default_id), skipped
    )
