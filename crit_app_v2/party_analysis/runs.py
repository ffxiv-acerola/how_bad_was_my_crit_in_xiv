"""Serialize party calculations across background callback processes."""

import logging
import os
from datetime import UTC, datetime
from time import perf_counter

from filelock import FileLock

from crit_app_v2.config import DASH_CACHE_DIR
from crit_app_v2.party_analysis.calculation.party_calculation import ProgressCallback
from crit_app_v2.party_analysis.persistence.load import load_saved_party_analysis
from crit_app_v2.party_analysis.persistence.prior_analyses import (
    find_prior_party_analyses,
)
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.party_analysis.workflow import PartyRunOutcome, run_party_analysis

logger = logging.getLogger(__name__)


def run_serial_party_analysis(
    party: PreparedPartyAnalysis,
    on_progress: ProgressCallback,
    *,
    run_id: str,
    saved_analysis_id: str | None = None,
) -> PartyRunOutcome:
    """Run one party at a time, refreshing prior results after acquiring the lock.

    Parameters
    ----------
    party
        Validated party inputs for the submitted calculation.
    on_progress
        Callback reporting completed players, status and active player ID.
    run_id
        Unique execution identifier for diagnostics.
    saved_analysis_id
        Existing party to refresh under its original ID, when applicable.

    Returns
    -------
    PartyRunOutcome
        Metadata for the completed or reused party result.

    Notes
    -----
    The OS-backed file lock is shared by all background processes and is released
    if the holder exits. Prior results are resolved inside the lock to reuse work
    completed while waiting and avoid calculating duplicate submissions.
    """
    lock = FileLock(DASH_CACHE_DIR / "party-analysis.lock")
    started = perf_counter()
    logger.info(
        "Party run waiting: timestamp=%s pid=%s run_id=%s",
        datetime.now(UTC).isoformat(),
        os.getpid(),
        run_id,
    )
    on_progress(0, "Waiting to analyze party", None)
    with lock:
        logger.info(
            "Party run started: timestamp=%s pid=%s run_id=%s wait_seconds=%.3f",
            datetime.now(UTC).isoformat(),
            os.getpid(),
            run_id,
            perf_counter() - started,
        )
        if saved_analysis_id is None:
            prior = find_prior_party_analyses(party)
        else:
            saved = load_saved_party_analysis(saved_analysis_id)
            if saved is None:
                raise ValueError("The saved party analysis is unavailable.")
            party, prior = saved.prepared, saved.prior
        return run_party_analysis(party, prior, on_progress, run_id=run_id)
