"""Pickle persistence for player-analysis rotations and distributions."""

import os
import pickle
import tempfile
from datetime import date
from glob import escape
from pathlib import Path
from typing import cast

from crit_app_v2.config import BLOB_URI
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    PlayerDpsDistribution,
)
from crit_app_v2.player_analysis.calculation.rotation_table import RotationTableResult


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
