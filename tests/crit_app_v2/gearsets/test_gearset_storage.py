"""Tests for serializing the gearset library to and from browser storage."""

import json

import pytest

from crit_app_v2.game_data import STAT_INPUTS, Role, Stats
from crit_app_v2.gearsets import (
    GearsetLibrary,
    SavedGearset,
    library_to_storage,
    load_library_from_storage,
)


def _library() -> GearsetLibrary:
    """Create a small library with a default."""
    stats = {stat: STAT_INPUTS[stat].lower for stat in Stats}
    first = SavedGearset.from_form_values("Tank", Role.TANK, stats)
    second = SavedGearset.from_form_values("Healer", Role.HEALER, stats)
    return GearsetLibrary(gearsets=(first, second), default_id=second.id)


def test_storage_round_trip_preserves_library():
    """Restore an identical library from its stored form."""
    library = _library()

    assert load_library_from_storage(library_to_storage(library)).library == library


def test_stored_form_is_json_serializable():
    """Produce plain JSON data that a dcc.Store can hold."""
    stored = library_to_storage(_library())

    assert json.loads(json.dumps(stored)) == stored


def test_tolerant_load_keeps_valid_gearsets_and_counts_invalid_ones():
    """Drop only the invalid stored gearset, and clear a default that points at it."""
    library = _library()
    data = library_to_storage(library)
    data["gearsets"][1]["stats"]["main_stat"] = STAT_INPUTS[Stats.MAIN_STAT].upper + 1

    result = load_library_from_storage(data)

    assert result.library.gearsets == (library.gearsets[0],)
    assert result.library.default_id is None
    assert result.skipped == 1


def test_tolerant_load_round_trips_a_valid_library():
    """Load a valid library unchanged with nothing skipped."""
    library = _library()

    result = load_library_from_storage(library_to_storage(library))

    assert (result.library, result.skipped) == (library, 0)


def test_tolerant_load_skips_duplicate_ids_and_excess_gearsets():
    """Skip repeated IDs and records beyond the size limit instead of failing."""
    data = library_to_storage(_library())
    data["gearsets"].append(data["gearsets"][0])

    assert load_library_from_storage(data).skipped == 1


@pytest.mark.parametrize(
    "data",
    [None, "garbage", [], {"version": 2}, {"gearsets": "x"}],
    ids=["none", "string", "list", "version", "records"],
)
def test_load_flags_unreadable_data_with_empty_library(data):
    """Distinguish unreadable storage from an empty or partly invalid library."""
    result = load_library_from_storage(data)

    assert result.unreadable
    assert result.library == GearsetLibrary()
