"""Build history records from completed analyses."""

from datetime import datetime

from crit_app_v2.analysis_history.models import AnalysisScope, HistoryRecord
from crit_app_v2.game_data import JOB_SPECS, Job
from crit_app_v2.game_data.encounters import get_encounter_spec


def encounter_history_label(encounter_id: int, phase_id: int) -> str:
    """Return the encounter's short label, including its selected phase."""
    spec = get_encounter_spec(encounter_id)
    label = spec.short_name if spec is not None else ""
    if phase_id > 0:
        label += f" p{phase_id}"
    return label


def build_player_history_record(
    analysis_id: str,
    analysis_datetime: datetime,
    log_datetime: datetime,
    encounter_id: int,
    phase_id: int,
    kill_time: float,
    job: Job,
    player_name: str,
    percentile: float,
) -> HistoryRecord:
    """Build the history record for a completed player analysis.

    Parameters
    ----------
    analysis_id
        Identifier of the saved analysis.
    analysis_datetime
        When the analysis was run.
    log_datetime
        When the analyzed fight took place.
    encounter_id
        FFLogs encounter ID; unknown encounters get an empty label.
    phase_id
        Analyzed phase; positive phases are appended to the encounter label.
    kill_time
        Analyzed duration in seconds.
    job
        Analyzed job.
    player_name
        Analyzed character name.
    percentile
        Result as a fraction; clamped to the range 0 to 1.

    Raises
    ------
    pydantic.ValidationError
        If the values do not form a valid record, such as a negative duration.
    """
    return HistoryRecord(
        analysis_id=analysis_id,
        scope=AnalysisScope.PLAYER,
        analysis_datetime=analysis_datetime,
        log_datetime=log_datetime,
        encounter_short_name=encounter_history_label(encounter_id, phase_id),
        kill_time=kill_time,
        job=JOB_SPECS[job].icon_glyph,
        player_name=player_name,
        percentile=min(max(percentile, 0.0), 1.0),
    )
