"""Pickle persistence for player and party analysis results."""

import os
import pickle
import tempfile
from datetime import date
from glob import escape
from pathlib import Path
from typing import cast

from crit_app_v2.config import BLOB_URI
from crit_app_v2.party_analysis.calculation.results import PartyAnalysisResult
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    PlayerDpsDistribution,
)
from crit_app_v2.player_analysis.calculation.rotation_table import RotationTableResult


def save_party_analysis_blob(
    analysis_id: str, result: PartyAnalysisResult, blob_uri: Path = BLOB_URI
) -> None:
    """Atomically write a compact v2 party result under its analysis ID.

    Parameters
    ----------
    analysis_id
        Canonical party analysis ID used to name the blob.
    result
        Compact party result prepared for storage.
    blob_uri
        Base directory for analysis blobs.

    Raises
    ------
    OSError
        If the destination cannot be created or written.
    pickle.PickleError
        If the result cannot be serialized.
    """
    directory = blob_uri / "party-analyses"
    directory.mkdir(parents=True, exist_ok=True)
    _write_pickle(directory / f"party-analysis-{analysis_id}.pkl", result)


def load_party_analysis_blob(
    analysis_id: str, blob_uri: Path = BLOB_URI
) -> PartyAnalysisResult:
    """Read an application-owned party blob, rejecting legacy result types.

    Parameters
    ----------
    analysis_id
        Canonical ID of the saved party analysis.
    blob_uri
        Base directory for analysis blobs.

    Returns
    -------
    PartyAnalysisResult
        Saved v2 party damage distributions and result metadata.

    Raises
    ------
    FileNotFoundError
        If the party blob does not exist.
    ValueError
        If the saved object is not a v2 party result.
    pickle.UnpicklingError
        If the blob cannot be deserialized.
    """
    with (blob_uri / "party-analyses" / f"party-analysis-{analysis_id}.pkl").open(
        "rb"
    ) as file:
        result = cast(object, pickle.load(file))
    if not isinstance(result, PartyAnalysisResult):
        raise ValueError("Saved distribution is not a v2 party analysis result.")
    return result


def save_player_analysis_blobs(
    analysis_id: str,
    rotation: object,
    distribution: PlayerDpsDistribution,
    blob_uri: Path = BLOB_URI,
) -> None:
    """Atomically persist rotation and compact distribution pickle files.

    Parameters
    ----------
    analysis_id
        Identifier used to name both blob files.
    rotation
        Rotation-table object required by the result visualization.
    distribution
        Validated, reduced DPS distribution model.
    blob_uri
        Directory where application analysis blobs are stored.

    Raises
    ------
    OSError
        If the destination cannot be created or written.
    pickle.PickleError
        If either object cannot be serialized.
    """
    save_rotation_blob(analysis_id, rotation, blob_uri)
    save_distribution_blob(analysis_id, distribution, blob_uri)


def save_rotation_blob(
    analysis_id: str,
    rotation: object,
    blob_uri: Path = BLOB_URI,
    date_prefix: date | None = None,
) -> None:
    """Atomically replace a saved rotation without modifying its distribution."""
    blob_uri.mkdir(parents=True, exist_ok=True)
    prefix = (date_prefix or date.today()).strftime("%Y-%m-%d")
    _write_pickle(
        blob_uri / f"{prefix}-rotation-object-{analysis_id}.pkl",
        rotation,
    )


def save_distribution_blob(
    analysis_id: str,
    distribution: PlayerDpsDistribution,
    blob_uri: Path = BLOB_URI,
    date_prefix: date | None = None,
) -> None:
    """Atomically replace a saved compact DPS distribution."""
    blob_uri.mkdir(parents=True, exist_ok=True)
    prefix = (date_prefix or date.today()).strftime("%Y-%m-%d")
    _write_pickle(
        blob_uri / f"{prefix}-job-analysis-data-{analysis_id}.pkl",
        distribution,
    )


def load_rotation_blob(
    analysis_id: str, blob_uri: Path = BLOB_URI
) -> RotationTableResult:
    """Load a trusted application-owned rotation pickle."""
    matches = sorted(blob_uri.glob(f"*-rotation-object-{escape(analysis_id)}.pkl"))
    if not matches:
        raise FileNotFoundError(f"No rotation blob found for analysis {analysis_id}.")
    blob_path = matches[-1]
    with blob_path.open("rb") as file:
        rotation = cast(object, pickle.load(file))
    for field in (
        "rotation_df",
        "actions_df",
        "fight_dps_time",
        "fight_name",
        "fight_start_time",
    ):
        if not hasattr(rotation, field):
            raise ValueError(f"Saved rotation is missing {field}.")
    return cast(RotationTableResult, rotation)


def load_distribution_blob(
    analysis_id: str, blob_uri: Path = BLOB_URI
) -> PlayerDpsDistribution:
    """Load a trusted v2 distribution pickle, rejecting other blob formats."""
    matches = sorted(blob_uri.glob(f"*-job-analysis-data-{escape(analysis_id)}.pkl"))
    if not matches:
        raise FileNotFoundError(
            f"No distribution blob found for analysis {analysis_id}."
        )
    blob_path = matches[-1]
    with blob_path.open("rb") as file:
        distribution = cast(object, pickle.load(file))
    if not isinstance(distribution, PlayerDpsDistribution):
        raise ValueError("Saved distribution is not a v2 player distribution.")
    return distribution


def _write_pickle(path: Path, value: object) -> None:
    """Write one pickle to a temporary file before replacing its destination."""
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary_path = Path(file.name)
            pickle.dump(value, file, protocol=pickle.HIGHEST_PROTOCOL)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
