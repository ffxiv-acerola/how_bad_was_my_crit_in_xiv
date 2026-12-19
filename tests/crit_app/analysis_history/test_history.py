"""Tests for analysis-history models, legacy conversion, and store serialization."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from crit_app.analysis_history import (
    AnalysisScope,
    Hierarchy,
    HistoryLibrary,
    HistoryRecord,
    build_player_history_record,
    history_from_storage,
    history_to_storage,
    read_legacy_history,
)
from crit_app.game_data import Job

ANALYZED = datetime(2025, 4, 10, 11, 30, 0, 123456)
LOGGED = datetime(2025, 4, 9, 20, 0, 0)


def _record(analysis_id: str = "a", **overrides) -> HistoryRecord:
    """Build a valid player history record."""
    values = {
        "analysis_id": analysis_id,
        "scope": AnalysisScope.PLAYER,
        "analysis_datetime": ANALYZED,
        "log_datetime": LOGGED,
        "encounter_short_name": "m1s",
        "kill_time": 123.456,
        "job": "whm",
        "player_name": "Player",
        "percentile": 0.5,
    }
    values.update(overrides)
    return HistoryRecord(**values)


def _legacy(**overrides) -> dict:
    """Build a legacy store entry as the legacy app wrote it."""
    entry = {
        "analysis_id": "legacy-1",
        "analysis_scope": "Player Analysis",
        "analysis_datetime": "2025-04-10T11:30:00.123456",
        "log_datetime": "2025-04-09T20:00:00.000000",
        "encounter_short_name": "p12sp2 p1",
        "kill_time": "02:03.456",
        "job": "whm",
        "player_name": "Player",
        "analysis_percentile": 0.42,
        "hierarchy": None,
        "hierarchy_id": None,
    }
    entry.update(overrides)
    return entry


class TestHistoryRecord:
    """Rules of a single history record."""

    @pytest.mark.parametrize(
        "overrides",
        [
            {"hierarchy": Hierarchy.PARENT},
            {"hierarchy_id": "other"},
            {"party_size": 8},
        ],
        ids=["hierarchy", "hierarchy-id", "party-size"],
    )
    def test_player_analysis_rejects_hierarchy(self, overrides):
        """A player analysis cannot carry party hierarchy information."""
        with pytest.raises(ValidationError):
            _record(**overrides)

    def test_party_analysis_accepts_hierarchy(self):
        """A party analysis may be a parent or child."""
        record = _record(scope=AnalysisScope.PARTY, hierarchy=Hierarchy.CHILD)
        assert record.hierarchy is Hierarchy.CHILD

    def test_child_cannot_have_party_size(self):
        """Only a party's own result has a party size."""
        with pytest.raises(ValidationError):
            _record(scope=AnalysisScope.PARTY, hierarchy=Hierarchy.CHILD, party_size=8)

    @pytest.mark.parametrize("percentile", [-0.01, 1.01], ids=["below", "above"])
    def test_percentile_must_be_a_fraction(self, percentile):
        """Percentiles outside 0 to 1 are rejected."""
        with pytest.raises(ValidationError):
            _record(percentile=percentile)

    @pytest.mark.parametrize("percentile", [0.0, 1.0], ids=["lower", "upper"])
    def test_percentile_bounds_are_inclusive(self, percentile):
        """The percentile bounds themselves are valid."""
        assert _record(percentile=percentile).percentile == percentile


class TestHistoryLibrary:
    """Operations on the library."""

    def test_duplicate_keys_are_rejected(self):
        """Two records with the same analysis and hierarchy cannot coexist."""
        with pytest.raises(ValidationError):
            HistoryLibrary(records=(_record("a"), _record("a")))

    def test_upsert_replaces_matching_record(self):
        """Re-recording an analysis replaces it rather than duplicating it."""
        library = HistoryLibrary(records=(_record("a", percentile=0.1),))
        updated = library.upsert(_record("a", percentile=0.9))
        assert [r.percentile for r in updated.records] == [0.9]

    def test_upsert_can_preserve_original_analysis_time(self):
        """Replacing a record can keep when it was first analyzed."""
        library = HistoryLibrary(records=(_record("a"),))
        later = datetime(2026, 1, 1)
        updated = library.upsert(_record("a", analysis_datetime=later), preserve_analysis_datetime=True)
        assert updated.records[0].analysis_datetime == ANALYZED

    def test_same_analysis_with_different_hierarchy_is_distinct(self):
        """Hierarchy is part of the record key."""
        parent = _record("a", scope=AnalysisScope.PARTY, hierarchy=Hierarchy.PARENT)
        child = _record("a", scope=AnalysisScope.PARTY, hierarchy=Hierarchy.CHILD)
        assert len(HistoryLibrary(records=(parent,)).upsert(child).records) == 2

    def test_legacy_parent_and_current_party_share_identity(self):
        """A legacy parent record and its replacement merge into a single party."""
        old = _record("a", scope=AnalysisScope.PARTY, hierarchy=Hierarchy.PARENT)
        current = _record("a", scope=AnalysisScope.PARTY, party_size=8)
        assert HistoryLibrary(records=(current,)).merge(HistoryLibrary(records=(old,))).records == (current,)

    def test_legacy_child_in_different_parties_has_distinct_identity(self):
        """Reused player results can belong to different legacy party records."""
        child = _record("a", scope=AnalysisScope.PARTY, hierarchy=Hierarchy.CHILD, hierarchy_id="first")
        other = child.model_copy(update={"hierarchy_id": "second"})
        assert len(HistoryLibrary(records=(child,)).upsert(other).records) == 2

    def test_merge_prefers_own_record_and_keeps_others(self):
        """The receiving library wins conflicts and gains the other's extras."""
        mine = HistoryLibrary(records=(_record("a", percentile=0.9),))
        theirs = HistoryLibrary(records=(_record("a", percentile=0.1), _record("b", percentile=0.2)))
        merged = mine.merge(theirs)
        assert {r.analysis_id: r.percentile for r in merged.records} == {
            "a": 0.9,
            "b": 0.2,
        }

    def test_newest_first_orders_by_analysis_time(self):
        """Records are listed from most to least recently analyzed."""
        old = _record("old", analysis_datetime=datetime(2024, 1, 1))
        new = _record("new", analysis_datetime=datetime(2026, 1, 1))
        library = HistoryLibrary(records=(old, new))
        assert [r.analysis_id for r in library.newest_first()] == ["new", "old"]


class TestLegacyHistory:
    """Conversion of the legacy ``analysis-history`` store."""

    @pytest.mark.parametrize(
        ("time", "seconds"),
        [("10:00", 600), ("01:59.1000", 120)],
        ids=["whole-seconds", "rounding-rollover"],
    )
    def test_older_history_formats(self, time, seconds):
        """Read older capitalization, empty hierarchy IDs, and duration formats."""
        raw = _legacy(analysis_scope="Player analysis", hierarchy_id="", kill_time=time)
        (record,) = read_legacy_history([raw]).library.records
        assert record.kill_time == seconds and record.hierarchy_id is None

    def test_legacy_child_remains_accessible(self):
        """Keep an older party member link when the parent is unavailable."""
        raw = _legacy(analysis_scope="Player analysis", hierarchy="Child", hierarchy_id="party")
        (record,) = read_legacy_history([raw]).library.records
        assert record.scope is AnalysisScope.PLAYER and record.hierarchy is None

    def test_mixed_timezone_history_sorts(self):
        """A timezone-aware record does not prevent history from loading."""
        old = _record("old", analysis_datetime=datetime(2025, 1, 1))
        new = _record("new", analysis_datetime=datetime(2025, 1, 2, tzinfo=UTC))
        assert [record.analysis_id for record in HistoryLibrary(records=(old, new)).newest_first()] == ["new", "old"]

    def test_converts_a_legacy_entry(self):
        """A realistic legacy entry maps onto the new record."""
        result = read_legacy_history([_legacy()])
        (record,) = result.library.records
        assert result.skipped == 0
        assert record.scope is AnalysisScope.PLAYER
        assert record.kill_time == pytest.approx(123.456)
        assert record.percentile == 0.42
        assert record.analysis_datetime == ANALYZED
        assert record.encounter_short_name == "p12sp2 p1"

    def test_converts_party_hierarchy(self):
        """Party analyses keep their hierarchy so they merge without collisions."""
        entry = _legacy(analysis_scope="Party Analysis", hierarchy="Parent", hierarchy_id="x")
        (record,) = read_legacy_history([entry]).library.records
        assert (record.scope, record.hierarchy) == (
            AnalysisScope.PARTY,
            Hierarchy.PARENT,
        )

    @pytest.mark.parametrize(
        "entry",
        [
            _legacy(analysis_datetime="not a date"),
            _legacy(kill_time="soon"),
            _legacy(analysis_percentile=None),
            _legacy(analysis_id=""),
            _legacy(analysis_scope="Mystery"),
            "not a mapping",
        ],
        ids=["bad-date", "bad-kill-time", "no-percentile", "no-id", "bad-scope", "str"],
    )
    def test_malformed_entries_are_skipped_but_valid_ones_survive(self, entry):
        """One bad entry never discards the rest of the history."""
        result = read_legacy_history([entry, _legacy(analysis_id="good")])
        assert [r.analysis_id for r in result.library.records] == ["good"]
        assert result.skipped == 1

    @pytest.mark.parametrize("data", [None, {}, "x", 3], ids=["none", "dict", "str", "int"])
    def test_non_list_store_is_empty(self, data):
        """A missing or corrupted store reads as no history."""
        result = read_legacy_history(data)
        assert result.library.records == ()
        assert result.skipped == 0

    def test_duplicate_legacy_entries_are_collapsed(self):
        """Repeated keys in the legacy store do not break loading."""
        result = read_legacy_history([_legacy(), _legacy()])
        assert len(result.library.records) == 1


class TestStorage:
    """The v2 store round trip."""

    def test_round_trip(self):
        """Saving and loading returns an equal library."""
        library = HistoryLibrary(records=(_record("a"), _record("b")))
        assert history_from_storage(history_to_storage(library)) == library

    def test_invalid_records_are_dropped(self):
        """A corrupted record does not discard the rest of the store."""
        stored = history_to_storage(HistoryLibrary(records=(_record("a"),)))
        library = history_from_storage([{"analysis_id": "broken"}, *stored])
        assert [r.analysis_id for r in library.records] == ["a"]

    @pytest.mark.parametrize("data", [None, {}, "x"], ids=["none", "dict", "str"])
    def test_non_list_store_is_empty(self, data):
        """A missing or corrupted store loads as empty."""
        assert history_from_storage(data).records == ()


class TestBuildPlayerHistoryRecord:
    """Creating a record from a completed analysis."""

    def _build(self, **overrides) -> HistoryRecord:
        """Build a record with defaults for a Dancing Green analysis."""
        values = {
            "analysis_id": "a",
            "analysis_datetime": ANALYZED,
            "log_datetime": LOGGED,
            "encounter_id": 97,
            "phase_id": 0,
            "kill_time": 100.0,
            "job": Job.WHITE_MAGE,
            "player_name": "Player",
            "percentile": 0.5,
        }
        values.update(overrides)
        return build_player_history_record(**values)

    def test_labels_encounter_and_job(self):
        """The record uses the encounter short name and job-icon glyph."""
        record = self._build()
        assert (record.encounter_short_name, record.job) == ("m5s", "whm")

    def test_positive_phase_is_appended(self):
        """A phase analysis is distinguishable from the full fight."""
        assert self._build(phase_id=2).encounter_short_name == "m5s p2"

    def test_unknown_encounter_has_empty_label(self):
        """An encounter without a spec still produces a record."""
        assert self._build(encounter_id=-1).encounter_short_name == ""

    def test_percentile_is_clamped(self):
        """Rounding noise outside 0 to 1 does not invalidate the record."""
        assert self._build(percentile=1.0000001).percentile == 1.0
