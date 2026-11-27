"""Aggregate saved player analyses into usage counts."""

import pandas as pd

from crit_app_v2.db.analytics import ANALYTICS_COLUMNS
from crit_app_v2.game_data import JOB_SPECS, WORLD_REGIONS
from crit_app_v2.game_data.encounters import ENCOUNTER_SPECS

_JOB_ABBREVIATIONS = {
    spec.fflogs_name: spec.etro_name.upper() for spec in JOB_SPECS.values()
}


def available_patches() -> list[str]:
    """Return the distinct encounter patch ranges, oldest first."""
    return sorted({spec.relevant_patch for spec in ENCOUNTER_SPECS.values()})


def enrich_analysis_records(records: pd.DataFrame) -> pd.DataFrame:
    """Attach encounter reference data and readable names to analysis records.

    Parameters
    ----------
    records
        Frame with the columns of ``ANALYTICS_COLUMNS``.

    Returns
    -------
    pandas.DataFrame
        A copy with ``encounter_name``, ``content_type`` and ``relevant_patch``
        added; ``region`` mapped from world name to region; and ``job``
        abbreviated in upper case. Encounters without a spec get nulls.
    """
    reference = pd.DataFrame(
        [
            {
                "encounter_id": spec.encounter_id,
                "encounter_name": spec.name,
                "content_type": spec.content_type.value,
                "relevant_patch": spec.relevant_patch,
            }
            for spec in ENCOUNTER_SPECS.values()
        ]
    )
    enriched = records[ANALYTICS_COLUMNS].merge(
        reference, how="left", on="encounter_id"
    )
    enriched["region"] = enriched["region"].replace(WORLD_REGIONS)
    enriched["job"] = enriched["job"].replace(_JOB_ABBREVIATIONS)
    return enriched


def filter_by_patch(df: pd.DataFrame, patch: str | None) -> pd.DataFrame:
    """Keep rows from a patch range; ``None`` keeps every row."""
    if patch is None:
        return df
    return pd.DataFrame(df.loc[df["relevant_patch"] == patch])


def weekly_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Count analyses per week, with columns ``Date`` and ``Analysis Count``."""
    return (
        df.groupby("week_start")
        .size()
        .to_frame("Analysis Count")
        .reset_index()
        .rename(columns={"week_start": "Date"})
    )


def encounter_counts(df: pd.DataFrame, patch: str | None = None) -> pd.DataFrame:
    """Count analyses per encounter.

    Returns
    -------
    pandas.DataFrame
        Columns ``Encounter name``, ``Content type`` and ``Count``, ordered by
        content type and encounter ID.
    """
    counts = (
        filter_by_patch(df, patch)
        .groupby(["encounter_name", "content_type", "encounter_id"])
        .size()
        .to_frame("Count")
        .reset_index()
        .sort_values(["content_type", "encounter_id"])
        .rename(
            columns={"encounter_name": "Encounter name", "content_type": "Content type"}
        )
    )
    return pd.DataFrame(counts[["Encounter name", "Content type", "Count"]])


def role_job_counts(df: pd.DataFrame, patch: str | None = None) -> pd.DataFrame:
    """Count analyses per role and job; columns ``Role``, ``job``, ``Analysis Count``."""
    return (
        filter_by_patch(df, patch)
        .groupby(["role", "job"])
        .size()
        .to_frame("Analysis Count")
        .reset_index()
        .rename(columns={"role": "Role"})
    )


def region_counts(df: pd.DataFrame, patch: str | None = None) -> pd.DataFrame:
    """Count analyses per region; columns ``Region`` and ``Analysis Count``."""
    return (
        filter_by_patch(df, patch)
        .groupby(["region"])
        .size()
        .to_frame("Analysis Count")
        .reset_index()
        .rename(columns={"region": "Region"})
    )
