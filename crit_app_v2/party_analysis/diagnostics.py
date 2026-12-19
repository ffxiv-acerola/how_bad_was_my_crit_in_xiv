"""Structured scalar diagnostics for party analysis runs."""

import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from math import sqrt
from pathlib import Path

from crit_app_v2.party_analysis.calculation.dps_distribution import (
    PartyDamageDistribution,
)

logger = logging.getLogger(__name__)


def memory_usage() -> dict[str, float]:
    """Read current and process high-water RSS on Linux, in MiB."""
    if sys.platform != "linux":
        return {}
    try:
        fields = {}
        for line in Path("/proc/self/status").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in {"VmRSS", "VmHWM"}:
                fields["rss_mib" if key == "VmRSS" else "peak_process_rss_mib"] = (
                    int(value.split()[0]) / 1024
                )
        return fields
    except (OSError, ValueError, IndexError):
        return {}


@dataclass(frozen=True)
class PartyDiagnostics:
    """Common identifiers for machine-readable diagnostic events.

    Attributes
    ----------
    party_analysis_id
        Canonical ID of the calculated or reused party analysis.
    run_id
        Unique identifier for the current execution attempt.
    report_id, fight_id
        FFLogs report and resolved fight identifiers.
    encounter_id
        FFLogs encounter identifier.
    phase_id
        Selected encounter phase, or zero for the entire fight.
    """

    party_analysis_id: str
    run_id: str
    report_id: str
    fight_id: int
    encounter_id: int
    phase_id: int

    def emit(self, stage: str, level: int = logging.INFO, /, **values: object) -> None:
        """Emit a scalar JSON event with process memory usage.

        Parameters
        ----------
        stage
            Diagnostic event name identifying the workflow stage or measurement.
        level
            Standard Python logging severity.
        **values
            Additional event-specific measurements or identifiers.
        """
        logger.log(
            level,
            "%s",
            json.dumps(
                {
                    "event": "party_analysis",
                    "stage": stage,
                    "timestamp": datetime.now(UTC).isoformat(),
                    "pid": os.getpid(),
                    "run_id": self.run_id,
                    "party_analysis_id": self.party_analysis_id,
                    "report_id": self.report_id,
                    "fight_id": self.fight_id,
                    "encounter_id": self.encounter_id,
                    "phase_id": self.phase_id,
                    **memory_usage(),
                    **values,
                },
                default=str,
            ),
        )


def distribution_metrics(
    distribution: PartyDamageDistribution,
) -> dict[str, float | int | None]:
    """Compare independent and integrated moments for a full-resolution PDF.

    Parameters
    ----------
    distribution
        Normalized party damage PDF with independently calculated moments.

    Returns
    -------
    dict[str, float | int | None]
        Support size, expected and integrated moments, their differences,
        mean error in standard deviations and relative standard deviation error.
        Standardized errors are None when the expected variance is zero.
    """
    mean, variance, skewness = distribution.pdf_moments()
    expected_std = sqrt(distribution.variance)
    integrated_std = sqrt(max(variance, 0.0))
    return {
        "support_points": len(distribution.support),
        "expected_mean": float(distribution.mean),
        "expected_variance": float(distribution.variance),
        "expected_skewness": float(distribution.skewness),
        "integrated_mean": mean,
        "integrated_variance": variance,
        "integrated_skewness": skewness,
        "mean_error": mean - distribution.mean,
        "mean_error_sd": (mean - distribution.mean) / expected_std
        if expected_std
        else None,
        "std_relative_error": integrated_std / expected_std - 1
        if expected_std
        else None,
        "variance_error": variance - distribution.variance,
        "skewness_error": skewness - distribution.skewness,
    }
