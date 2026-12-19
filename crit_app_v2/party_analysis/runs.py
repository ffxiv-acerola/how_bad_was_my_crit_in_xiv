"""Single-worker party analysis execution and lightweight progress state."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Lock
from uuid import uuid4

from crit_app_v2.fflogs_encounters.errors import FFLogsError
from crit_app_v2.party_analysis.persistence.prior_analyses import (
    PriorPartyAnalyses,
    find_prior_party_analyses,
)
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.party_analysis.workflow import PartyRunOutcome, run_party_analysis

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PartyRunProgress:
    """A small immutable snapshot of an active or finished server-side run.

    Attributes
    ----------
    completed
        Number of completed player calculations.
    status
        Current user-facing stage description.
    active_player_id
        ID of the player currently being processed, if any.
    done
        Whether the run has reached a terminal state.
    outcome
        Completion metadata for a successful analysis, if available.
    fflogs_error
        Sanitized FFLogs error category and status code for a failed run, if any.
    """

    completed: int = 0
    status: str = "Waiting to analyze party"
    active_player_id: int | None = None
    done: bool = False
    outcome: PartyRunOutcome | None = None
    fflogs_error: FFLogsError | None = None


_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="party-analysis")
_lock = Lock()
_runs: dict[str, PartyRunProgress] = {}
_active: dict[str, PreparedPartyAnalysis] = {}


def _execute(
    run_id: str, party: PreparedPartyAnalysis, prior: PriorPartyAnalyses, queued: bool
) -> None:
    """Run the calculation serially and publish progress without retaining results.

    Parameters
    ----------
    run_id
        Unique identifier used to look up progress.
    party
        Validated party inputs for the calculation.
    prior
        Known prior analysis matches at submission time.
    queued
        Whether the run waited behind another party, requiring a refreshed
        prior analysis lookup before calculation.
    """

    def progress(completed: int, status: str, active_player_id: int | None) -> None:
        """Publish the current progress to the server-side registry.

        Parameters
        ----------
        completed
            Number of completed player calculations.
        status
            Current stage description.
        active_player_id
            Player being processed, or None for party-wide work.
        """
        with _lock:
            _runs[run_id] = PartyRunProgress(completed, status, active_player_id)

    outcome = None
    fflogs_error = None
    started = False
    try:
        # A queued run may have acquired matching results while another party ran.
        if queued:
            prior = find_prior_party_analyses(party)
        started = True
        outcome = run_party_analysis(party, prior, progress, run_id=run_id)
    except FFLogsError as error:
        # Retain only safe categorization, never the original exception traceback.
        fflogs_error = FFLogsError(error.category, status_code=error.status_code)
    except Exception:
        if not started:
            logger.exception("Unable to look up prior results for party run %s", run_id)
    finally:
        with _lock:
            current = _runs[run_id]
            _runs[run_id] = replace(
                current,
                done=True,
                outcome=outcome,
                active_player_id=None,
                fflogs_error=fflogs_error,
            )
            _active.pop(run_id, None)
            finished = [key for key, state in _runs.items() if state.done]
            for key in finished[:-64]:
                _runs.pop(key, None)


def start_party_run(party: PreparedPartyAnalysis, prior: PriorPartyAnalyses) -> str:
    """Schedule one party on the serial worker, coalescing identical active inputs.

    Parameters
    ----------
    party
        Validated party inputs for analysis.
    prior
        Known prior matches when the request was submitted.

    Returns
    -------
    str
        Run ID for a new submission or an identical active submission.
    """
    with _lock:
        for run_id, active_party in _active.items():
            if active_party == party:
                return run_id
        run_id = str(uuid4())
        queued = bool(_active)
        _runs[run_id] = PartyRunProgress()
        _active[run_id] = party
        _ = _executor.submit(_execute, run_id, party, prior, queued)
        return run_id


def get_party_run(run_id: str) -> PartyRunProgress | None:
    """Return the current immutable progress snapshot for a run.

    Parameters
    ----------
    run_id
        ID returned when the party run was scheduled.

    Returns
    -------
    PartyRunProgress or None
        Latest progress state, or None for an unknown or expired run.
    """
    with _lock:
        return _runs.get(run_id)
