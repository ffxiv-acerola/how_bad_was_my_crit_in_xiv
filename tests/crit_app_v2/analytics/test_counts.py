"""Tests for aggregating saved analyses into usage counts."""

import pandas as pd
import pytest

from crit_app_v2.analytics import (
    available_patches,
    encounter_counts,
    enrich_analysis_records,
    region_counts,
    role_job_counts,
    weekly_counts,
)
from crit_app_v2.game_data.encounters import ENCOUNTER_SPECS

OLD_ID = 88
NEW_ID = 97
OLD_PATCH = ENCOUNTER_SPECS[OLD_ID].relevant_patch
NEW_PATCH = ENCOUNTER_SPECS[NEW_ID].relevant_patch


@pytest.fixture
def records() -> pd.DataFrame:
    """Raw analysis records across two patches, one unknown encounter, and a null."""
    rows = [
        ("a", "2025-01-06", NEW_ID, "Healer", "WhiteMage", "Cerberus"),
        ("b", "2025-01-06", NEW_ID, "Healer", "WhiteMage", "Gilgamesh"),
        ("c", "2025-01-13", OLD_ID, "Tank", "Warrior", "Cerberus"),
        ("d", "2025-01-13", -1, "Tank", "Warrior", "Cerberus"),
        ("e", "2025-01-13", None, None, None, None),
    ]
    frame = pd.DataFrame(
        rows,
        columns=["analysis_id", "week_start", "encounter_id", "role", "job", "region"],
    )
    frame["creation_ts"] = pd.to_datetime(frame["week_start"])
    frame["week_start"] = pd.to_datetime(frame["week_start"])
    return enrich_analysis_records(frame)


def test_available_patches_are_distinct_and_ordered():
    """Patch options are unique and oldest first."""
    patches = available_patches()
    assert patches == sorted(set(patches))
    assert OLD_PATCH in patches and NEW_PATCH in patches


def test_enrichment_abbreviates_jobs_and_maps_regions(records):
    """Jobs are upper-case abbreviations and worlds become regions."""
    assert set(records["job"].dropna()) == {"WHM", "WAR"}
    assert set(records["region"].dropna()) <= {"NA", "EU", "JP", "OCE", "Cerberus", "Gilgamesh"}
    assert records.loc[records["analysis_id"] == "c", "encounter_name"].item() == (ENCOUNTER_SPECS[OLD_ID].name)


def test_unknown_encounters_have_no_reference_data(records):
    """Encounters without a spec get null reference data rather than failing."""
    unknown = records[records["analysis_id"] == "d"]
    assert unknown["relevant_patch"].isna().all()


def test_patch_filter_limits_every_count(records):
    """Filtering by patch only counts that patch's analyses."""
    assert encounter_counts(records, NEW_PATCH)["Count"].tolist() == [2]
    assert role_job_counts(records, NEW_PATCH)["Analysis Count"].tolist() == [2]
    assert region_counts(records, NEW_PATCH)["Analysis Count"].sum() == 2


def test_no_patch_counts_known_encounters(records):
    """Without a filter, every analysis with a known encounter is counted."""
    assert encounter_counts(records)["Count"].sum() == 3


def test_weekly_counts_group_by_week(records):
    """Analyses are counted in the week they were created."""
    weekly = weekly_counts(records)
    assert weekly["Analysis Count"].tolist() == [2, 3]


def test_empty_records_produce_empty_counts():
    """No analyses yield empty tables rather than errors."""
    empty = enrich_analysis_records(
        pd.DataFrame(
            {
                "analysis_id": [],
                "creation_ts": pd.to_datetime([]),
                "week_start": pd.to_datetime([]),
                "encounter_id": [],
                "role": [],
                "job": [],
                "region": [],
            }
        )
    )
    assert encounter_counts(empty, NEW_PATCH).empty
    assert role_job_counts(empty).empty
    assert region_counts(empty).empty
