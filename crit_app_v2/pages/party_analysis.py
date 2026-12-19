"""Party-analysis encounter loading page."""

import logging
import sqlite3
from datetime import datetime
from typing import Any

import dash
import dash_mantine_components as dmc
from dash import (
    ALL,
    MATCH,
    Input,
    Output,
    State,
    callback,
    no_update,
)
from dash.exceptions import PreventUpdate
from pydantic import ValidationError

from crit_app_v2.analysis_history import (
    history_from_storage,
    history_to_storage,
    read_legacy_history,
)
from crit_app_v2.analysis_history.party_records import build_party_history_record
from crit_app_v2.build_providers import validate_job_stats_form
from crit_app_v2.build_providers.party_builds import (
    PartyBuildIssueKind,
    fetch_party_builds,
)
from crit_app_v2.config import DEBUG
from crit_app_v2.db.encounter import load_encounter, save_encounter
from crit_app_v2.fflogs_encounters.encounter_preparation import (
    EncounterPreparationError,
    prepare_encounter,
)
from crit_app_v2.fflogs_encounters.encounters import fetch_encounter
from crit_app_v2.fflogs_encounters.errors import FFLogsError
from crit_app_v2.fflogs_encounters.models import Encounter
from crit_app_v2.game_data import JOB_SPECS, Role, Stats
from crit_app_v2.game_data.encounters import is_party_analyzeable
from crit_app_v2.game_data.roles import required_stats
from crit_app_v2.party_analysis.load import (
    load_saved_party_analysis,
    load_saved_party_member,
)
from crit_app_v2.party_analysis.models import PreparedPartyAnalysis
from crit_app_v2.party_analysis.preparation import (
    PartyPreparationError,
    PartyPreparationErrorCode,
    prepare_party_analysis,
)
from crit_app_v2.party_analysis.prior_analyses import find_prior_party_analyses
from crit_app_v2.party_analysis.runs import get_party_run, start_party_run
from crit_app_v2.ui.build_errors import build_error_message
from crit_app_v2.ui.fflogs_encounter import (
    encounter_title,
    encounter_to_store,
    party_fflogs_encounter_card,
    phase_select_state,
    unsupported_encounter_message,
)
from crit_app_v2.ui.fflogs_errors import fflogs_error_message
from crit_app_v2.ui.party_builds import (
    party_build_accordion,
    quick_build_columns,
    quick_build_rows,
)
from crit_app_v2.ui.party_results import party_result_card
from crit_app_v2.ui.player_results import player_result_tabs

dash.register_page(
    __name__,
    path="/party_analysis",
    path_template="/party_analysis/<analysis_id>",
    name="Party Analysis",
)
logger = logging.getLogger(__name__)

# Reproducible local input for working on the party analysis pipeline.
_DEV_REPORT_ID = "A1FvgV7JtLYhfp8T"
_DEV_FIGHT_ID = 377
_DEV_STAT_ORDER = (
    Stats.MAIN_STAT,
    Stats.DETERMINATION,
    Stats.SPEED_STAT,
    Stats.CRITICAL_HIT,
    Stats.DIRECT_HIT,
    Stats.WEAPON_DAMAGE,
    Stats.TENACITY,
)
_DEV_BUILD_VALUES = {
    1356: (6472, 3146, 420, 3595, 1230, 158, 676),
    1357: (6472, 3146, 420, 3595, 1230, 158, 676),
    1358: (6496, 2866, 1237, 3388, 1014, 158),
    1362: (6496, 2866, 1237, 3388, 1014, 158),
    1359: (6516, 2586, 474, 3605, 1982, 158),
    1360: (6513, 2586, 420, 3605, 2036, 158),
    1361: (6513, 2765, 474, 3585, 1823, 158),
    794: (6513, 2449, 420, 3548, 2230, 158),
}


def layout(analysis_id: str | None = None, **_kwargs: object) -> dmc.Container:
    """Render the party form or a saved party with its original inputs."""
    if analysis_id is not None:
        try:
            saved = load_saved_party_analysis(analysis_id)
            if saved is None:
                return dmc.Container(
                    dmc.Stack(
                        [
                            dmc.Title("404 Not Found"),
                            dmc.Text("This party analysis link does not exist."),
                            dmc.Anchor("New party analysis", href="/party_analysis"),
                        ]
                    ),
                    size="xl",
                    py="xl",
                )
            prepared = saved.prepared
            builds = {
                entry.player.player_id: {
                    stat: getattr(entry.stats.build.stats, stat.value)
                    for stat in required_stats(entry.player.role)
                }
                for entry in prepared.players
            }
            run_data = None
            if saved.result is None:
                run_id = start_party_run(prepared, saved.prior)
                run_data = _party_run_data(
                    prepared, encounter_to_store(prepared.encounter), run_id
                )
            return dmc.Container(
                dmc.Stack(
                    [
                        party_fflogs_encounter_card(
                            prepared.encounter,
                            builds,
                            phase_id=prepared.phase_id,
                            run_data=run_data,
                            completed=saved.result is not None,
                        ),
                        dmc.Box(
                            party_result_card(saved)
                            if saved.result is not None
                            else None,
                            id="party-results",
                        ),
                    ]
                ),
                size="xl",
                py="xl",
            )
        except Exception:
            logger.exception("Unable to load party analysis %s", analysis_id)
            return dmc.Container(
                dmc.Alert(
                    "Unable to load this party analysis. Please try again later.",
                    title="Analysis unavailable",
                    color="red",
                ),
                size="xl",
                py="xl",
            )
    encounter = None
    if DEBUG:
        try:
            encounter = load_encounter(_DEV_REPORT_ID, _DEV_FIGHT_ID)
        except (sqlite3.Error, ValueError):
            logger.exception("Unable to load the example party encounter")
    builds = (
        {
            player_id: dict(zip(_DEV_STAT_ORDER[: len(values)], values, strict=True))
            for player_id, values in _DEV_BUILD_VALUES.items()
        }
        if encounter is not None
        else None
    )
    return dmc.Container(
        dmc.Stack(
            [
                party_fflogs_encounter_card(encounter, builds),
                dmc.Box(id="party-results"),
            ]
        ),
        size="xl",
        py="xl",
    )


@callback(
    Output("party-loaded-encounter", "data"),
    Output("party-fflogs-url", "error"),
    Output("party-fflogs-url", "value"),
    Output("party-encounter-name-time", "children"),
    Output("party-phase-select", "data"),
    Output("party-phase-select", "value"),
    Output("party-phase-select", "style"),
    Output("party-quick-build-grid", "data"),
    Output("party-quick-build-input", "style"),
    Output("party-build-accordion", "children"),
    Output("party-loaded-builds", "data", allow_duplicate=True),
    Output("party-build-warning", "children", allow_duplicate=True),
    Output("party-build-warning", "hide", allow_duplicate=True),
    Output("party-analysis-feedback", "children", allow_duplicate=True),
    Input("party-fflogs-url-button", "n_clicks"),
    State("party-fflogs-url", "value"),
    running=[(Output("party-fetch-gearsets", "disabled"), True, False)],
    prevent_initial_call=True,
)
def load_party_encounter(n_clicks: int | None, raw_url: str | None):
    """Fetch, persist, and display a supported party encounter."""
    if not n_clicks:
        return (no_update,) * 14

    unchanged = (no_update,) * 12
    if not raw_url or not raw_url.strip():
        return (no_update, "Enter an FFLogs report URL.", *unchanged)

    try:
        encounter = fetch_encounter(raw_url)
    except FFLogsError as error:
        return (no_update, fflogs_error_message(error), *unchanged)

    if not is_party_analyzeable(encounter.encounter_id):
        return (no_update, unsupported_encounter_message(encounter), *unchanged)

    save_encounter(encounter)
    return (
        encounter_to_store(encounter),
        None,
        str(encounter.encounter_url.build_url),
        encounter_title(encounter),
        *phase_select_state(encounter),
        quick_build_rows(encounter),
        {"display": "block"},
        party_build_accordion(encounter),
        None,
        "",
        True,
        "",
    )


@callback(
    Output({"type": "party-stat", "player_id": ALL, "stat": ALL}, "value"),
    Output("party-loaded-builds", "data"),
    Output("party-build-warning", "children"),
    Output("party-build-warning", "hide"),
    Input("party-fetch-gearsets", "n_clicks"),
    State("party-quick-build-grid", "data"),
    State("party-loaded-encounter", "data"),
    State("party-fflogs-url", "value"),
    State({"type": "party-stat", "player_id": ALL, "stat": ALL}, "id"),
    State("party-loaded-builds", "data"),
    running=[
        (Output("party-fetch-gearsets", "disabled"), True, False),
        (Output("party-fetch-gearsets", "loading"), True, False),
        (Output("party-fflogs-url", "disabled"), True, False),
        (Output("party-fflogs-url-button", "disabled"), True, False),
        (Output("party-job-builds", "disabled"), True, False),
        (
            Output("party-quick-build-grid", "columns"),
            quick_build_columns(editable=False),
            quick_build_columns(),
        ),
    ],
    prevent_initial_call=True,
)
def fetch_gearsets(n_clicks, rows, encounter_data, raw_url, stat_ids, previous):
    """Load builds and apply successful stats to their player-specific inputs."""
    if not n_clicks:
        return (no_update,) * 4
    unchanged = [no_update] * len(stat_ids or [])
    try:
        if not raw_url or not isinstance(encounter_data, dict):
            raise EncounterPreparationError(unavailable=False)
        encounter = prepare_encounter(raw_url, encounter_data)
    except EncounterPreparationError:
        return (
            unchanged,
            no_update,
            "Please resubmit the FFLogs URL; the encounter changed or is unavailable.",
            False,
        )
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        return (
            unchanged,
            no_update,
            "The build list is unavailable. Reload the encounter and try again.",
            False,
        )
    batch = fetch_party_builds(encounter, rows)
    successes = {item.player_id: item for item in batch.successes}
    stat_values = [
        getattr(successes[item["player_id"]].build.stats, item["stat"], no_update)
        if item.get("player_id") in successes
        else no_update
        for item in (stat_ids or [])
    ]
    references = (
        dict(previous.get("players", {}))
        if isinstance(previous, dict)
        and previous.get("encounter") == encounter_data
        and isinstance(previous.get("players"), dict)
        else {}
    )
    for item in batch.successes:
        references[str(item.player_id)] = {
            "url": item.url,
            "loaded": item.loaded,
            "selected_index": item.selected_index,
        }
    messages = {
        PartyBuildIssueKind.SET_REQUIRED: "Select a specific set in XIVGear and copy its link.",
        PartyBuildIssueKind.ROLE_MISMATCH: "The gearset's role does not match this player.",
        PartyBuildIssueKind.INVALID_STATS: "The gearset has invalid stats. Check its values and try again.",
        PartyBuildIssueKind.INVALID_ROW: "This build row is invalid. Reload the encounter and try again.",
    }
    issues = [
        f"{issue.player_name}: "
        + (
            build_error_message(issue.provider_error)
            if issue.provider_error is not None
            else messages[issue.kind]
        )
        for issue in batch.issues
    ]
    return (
        stat_values,
        {"encounter": encounter_data, "players": references},
        "\n".join(issues),
        not issues,
    )


@callback(
    Output("party-build-readiness", "children"),
    Input({"type": "party-build-status", "player_id": ALL}, "children"),
)
def party_build_readiness(statuses):
    """Summarize how many displayed player builds are ready."""
    statuses = statuses or []
    ready = sum(status == "Ready" for status in statuses)
    return f"{ready} of {len(statuses)} builds ready"


def _accordion_player_ids(encounter_data, accordion_ids):
    """Resolve the player IDs belonging to each rendered role accordion."""
    try:
        encounter = Encounter.model_validate(encounter_data)
        players_by_role = encounter.players_by_role()
        return [
            [str(player.player_id) for player in players_by_role[Role(item["role"])]]
            for item in accordion_ids
        ]
    except (ValidationError, ValueError, TypeError, KeyError):
        return None


@callback(
    Output({"type": "party-role-accordion", "role": ALL}, "value"),
    Input("party-toggle-builds", "n_clicks"),
    State({"type": "party-role-accordion", "role": ALL}, "id"),
    State({"type": "party-role-accordion", "role": ALL}, "value"),
    State("party-loaded-encounter", "data"),
    prevent_initial_call=True,
)
def toggle_all_party_builds(n_clicks, accordion_ids, current_values, encounter_data):
    """Expand all player panels, or collapse them when all are open."""
    if not n_clicks or not accordion_ids:
        return no_update
    player_ids = _accordion_player_ids(encounter_data, accordion_ids)
    if player_ids is None or len(player_ids) != len(current_values or []):
        return no_update
    all_open = all(
        set(players) <= set(value or [])
        for players, value in zip(player_ids, current_values, strict=True)
    )
    return [[] for _ in player_ids] if all_open else player_ids


@callback(
    Output("party-toggle-builds", "children"),
    Input({"type": "party-role-accordion", "role": ALL}, "value"),
    Input("party-loaded-encounter", "data"),
    State({"type": "party-role-accordion", "role": ALL}, "id"),
)
def party_build_toggle_label(current_values, encounter_data, accordion_ids):
    """Reflect whether every player panel is currently expanded."""
    if not accordion_ids or len(accordion_ids) != len(current_values or []):
        return "Expand all"
    player_ids = _accordion_player_ids(encounter_data, accordion_ids)
    if player_ids is None:
        return "Expand all"
    all_open = all(
        set(players) <= set(value or [])
        for players, value in zip(player_ids, current_values, strict=True)
    )
    return "Collapse all" if all_open else "Expand all"


@callback(
    Output({"type": "party-stat", "player_id": MATCH, "stat": ALL}, "error"),
    Output({"type": "party-build-status", "player_id": MATCH}, "children"),
    Output({"type": "party-build-status", "player_id": MATCH}, "color"),
    Input({"type": "party-stat", "player_id": MATCH, "stat": ALL}, "value"),
    State({"type": "party-stat", "player_id": MATCH, "stat": ALL}, "id"),
    State("party-loaded-encounter", "data"),
)
def validate_party_stats(values, ids, encounter_data):
    """Render field feedback and overall status for one player's draft."""
    unchanged = [no_update] * len(ids or [])
    if not ids or len(ids) != len(values or []) or not encounter_data:
        return unchanged, no_update, no_update
    try:
        encounter = Encounter.model_validate(encounter_data)
        player_id = ids[0]["player_id"]
        player = next(
            player for player in encounter.players if player.player_id == player_id
        )
        if any(item["player_id"] != player_id for item in ids):
            return unchanged, no_update, no_update
        stats = {stat: None for stat in Stats}
        for item, value in zip(ids, values, strict=True):
            stats[Stats(item["stat"])] = value
        validation = validate_job_stats_form(player.role, stats)
        errors = [validation.errors[Stats(item["stat"])] for item in ids]
        if validation.is_valid:
            status, color = "Ready", "green"
        elif any(
            error and stats[stat] not in (None, "")
            for stat, error in validation.errors.items()
        ):
            status, color = "Needs attention", "red"
        else:
            status, color = "Incomplete", "gray"
        return errors, status, color
    except (ValidationError, KeyError, TypeError, ValueError, StopIteration):
        return unchanged, no_update, no_update


@callback(
    Output("party-progress", "style"),
    Output("party-progress-jobs", "children"),
    Output("party-progress-bar", "value"),
    Output("party-progress-status", "children"),
    Output("party-analyze-button", "disabled"),
    Output("party-progress-timer", "disabled"),
    Output("party-inputs", "disableCollapse"),
    Input("party-run", "data"),
    Input("party-progress-timer", "n_intervals"),
    Input("party-loaded-encounter", "data"),
)
def show_party_progress(run_data, ticks, encounter):
    """Show one active player at a time, including when jobs repeat.

    Parameters
    ----------
    run_data
        Browser store containing the run ID, encounter and player icon data.
    ticks
        Interval tick count used to trigger a progress refresh.
    encounter
        Currently loaded browser encounter used to identify the displayed run.

    Returns
    -------
    tuple
        Progress visibility, player icons, percentage, status message, Analyze
        button disabled state, polling disabled state and whether the input
        panel must remain expanded, in callback order.
    """
    if not run_data or run_data["encounter"] != encounter:
        return {"display": "none"}, [], 0, "", False, True, False

    jobs = run_data["jobs"]
    run = get_party_run(run_data["run_id"])
    if run is None:
        return (
            {},
            [],
            0,
            "Analysis run is unavailable. Please try again.",
            False,
            True,
            False,
        )
    active = not run.done
    completed = len(jobs) if run.outcome is not None else run.completed
    icons = []
    for index, (glyph, job, player, player_id) in enumerate(jobs):
        current = active and player_id == run.active_player_id
        icons.append(
            dmc.Tooltip(
                dmc.Text(
                    glyph,
                    size="xl",
                    c="teal" if current or index < completed else "dimmed",
                    bg="teal.9" if current else "transparent",
                    style={
                        "fontFamily": "job-icons",
                        "borderRadius": "var(--mantine-radius-sm)",
                    },
                    px="xs",
                    attributes={"root": {"aria-hidden": "true"}},
                ),
                label=f"{job} · {player}",
            )
        )

    if active:
        status = run.status
    elif run.outcome is not None:
        outcome = run.outcome
        status = f"Analysis {'loaded' if outcome.reused else 'complete'} ({outcome.percentile:.1%} party percentile). ID: {outcome.analysis_id}"
    elif run.fflogs_error is not None:
        status = fflogs_error_message(run.fflogs_error)
    else:
        status = f"Party analysis failed. Check the server log and try again. Run: {run_data['run_id']}"
    return {}, icons, 100 * completed / len(jobs), status, active, not active, active


@callback(
    Output("party-analysis-feedback", "children"),
    Output("party-run", "data"),
    Output("party-progress-timer", "n_intervals"),
    Output("party-progress-timer", "max_intervals"),
    Input("party-analyze-button", "n_clicks"),
    State("party-loaded-encounter", "data"),
    State("party-fflogs-url", "value"),
    State("party-phase-select", "value"),
    State({"type": "party-stat", "player_id": ALL, "stat": ALL}, "id"),
    State({"type": "party-stat", "player_id": ALL, "stat": ALL}, "value"),
    State({"type": "party-build-status", "player_id": ALL}, "id"),
    State({"type": "party-build-status", "player_id": ALL}, "children"),
    prevent_initial_call=True,
)
def analyze_party(
    n_clicks,
    encounter,
    fflogs_url,
    phase,
    stat_ids,
    stats,
    status_ids,
    statuses,
):
    """Prepare the party, check prior results, and start a sequential analysis.

    Parameters
    ----------
    n_clicks
        Analyze button click count.
    encounter
        Browser encounter reference checked against the trusted server data.
    fflogs_url
        Currently submitted FFLogs report URL.
    phase
        Selected phase value, or zero for the entire fight.
    stat_ids, stats
        Pattern-matched stat input identifiers and corresponding entered values.
    status_ids, statuses
        Identifiers and readiness statuses for the rendered player builds.
        Readiness statuses provide preliminary form feedback before validation.

    Returns
    -------
    tuple
        Submission feedback, progress store data, initial interval count and
        maximum interval count, in callback order.
    """
    unchanged = (no_update,) * 3
    if not n_clicks:
        return (no_update, *unchanged)
    if not statuses or any(status != "Ready" for status in statuses):
        return ("Complete all player builds before analyzing the party.", *unchanged)
    try:
        if not fflogs_url or not isinstance(encounter, dict):
            raise EncounterPreparationError(unavailable=False)
        trusted_encounter = prepare_encounter(fflogs_url, encounter)
    except EncounterPreparationError:
        return (
            "Please resubmit the FFLogs URL; the encounter changed or is unavailable.",
            *unchanged,
        )
    except sqlite3.Error:
        logger.exception("Unable to load the party encounter")
        return ("The encounter is unavailable. Please try again later.", *unchanged)
    try:
        prepared = prepare_party_analysis(trusted_encounter, phase, stat_ids, stats)
    except PartyPreparationError as error:
        if error.code is PartyPreparationErrorCode.PAYLOAD:
            return (
                "The party builds are unavailable. Reload the encounter and try again.",
                *unchanged,
            )
        return (
            "The party encounter or builds are invalid. Review the log and player stats.",
            *unchanged,
        )
    try:
        prior = find_prior_party_analyses(prepared)
    except sqlite3.Error:
        logger.exception("Unable to look up prior party analyses")
        return (
            "Previous analyses are unavailable. Please try again later.",
            *unchanged,
        )
    run_id = start_party_run(prepared, prior)
    return "", _party_run_data(prepared, encounter, run_id), 0, -1


def _party_run_data(
    prepared: PreparedPartyAnalysis, encounter: dict[str, Any], run_id: str
) -> dict[str, object]:
    """Create browser progress state from a prepared roster and run ID.

    Parameters
    ----------
    prepared
        Validated roster to display.
    encounter
        Browser store for the encounter associated with the run.
    run_id
        Server-side progress identifier.

    Returns
    -------
    dict
        Progress store payload.
    """
    jobs = [
        (
            JOB_SPECS[entry.player.job].icon_glyph,
            JOB_SPECS[entry.player.job].display_name,
            entry.player.player_name,
            entry.player.player_id,
        )
        for entry in prepared.players
    ]
    return {"encounter": encounter, "jobs": jobs, "run_id": run_id}


@callback(
    Output("url", "pathname", allow_duplicate=True),
    Output("party-results", "children"),
    Output("party-inputs", "value"),
    Output("analysis-history-v2", "data", allow_duplicate=True),
    Input("party-progress-timer", "disabled"),
    Input("party-run", "data"),
    State("party-loaded-encounter", "data"),
    State("url", "pathname"),
    State("analysis-history-v2", "data"),
    State("analysis-history", "data"),
    prevent_initial_call=True,
)
def open_completed_party(
    disabled: bool,
    run_data: dict[str, Any] | None,
    encounter: dict[str, Any] | None,
    pathname: str | None,
    history_data: object = None,
    legacy_history_data: object = None,
):
    """Open the saved party after a successful run or refresh its current page.

    Parameters
    ----------
    disabled
        Whether progress polling has stopped.
    run_data
        Browser progress store for the submitted run.
    encounter
        Currently displayed encounter.
    pathname
        Current page path.
    history_data, legacy_history_data
        Browser history stores used to record the completed result and retain
        its original analysis time.

    Returns
    -------
    tuple
        Saved result path, refreshed results card, input panel state and history.
    """
    if not disabled or not run_data or run_data["encounter"] != encounter:
        raise PreventUpdate
    run = get_party_run(run_data["run_id"])
    if run is None or run.outcome is None:
        raise PreventUpdate
    analysis_id = run.outcome.analysis_id
    target = f"/party_analysis/{analysis_id}"
    history = no_update
    try:
        saved = load_saved_party_analysis(analysis_id)
        if saved is not None and saved.result is not None:
            try:
                record = build_party_history_record(saved, datetime.now())
                legacy = read_legacy_history(legacy_history_data).library
                previous = next(
                    (item for item in legacy.records if item.key == record.key), None
                )
                if previous is not None:
                    record = record.model_copy(
                        update={"analysis_datetime": previous.analysis_datetime}
                    )
                history = history_to_storage(
                    history_from_storage(history_data).upsert(
                        record, preserve_analysis_datetime=True
                    )
                )
            except Exception:
                logger.exception("Unable to record party history for %s", analysis_id)
            if pathname == target:
                return no_update, party_result_card(saved), None, history
    except Exception:
        logger.exception("Unable to display completed party %s", analysis_id)
    if pathname != target:
        return target, no_update, no_update, history
    return (
        no_update,
        dmc.Alert(
            "Unable to display party results. Reload this analysis to try again.",
            color="red",
        ),
        no_update,
        history,
    )


@callback(
    Output({"type": "party-member-results", "analysis_id": MATCH}, "children"),
    Output({"type": "party-member-link", "analysis_id": MATCH}, "href"),
    Input({"type": "party-result-player", "analysis_id": MATCH}, "value"),
    State({"type": "party-result-player", "analysis_id": MATCH}, "id"),
)
def show_party_member(player_analysis_id: str | None, selector_id: dict[str, str]):
    """Load and display the selected linked player's saved analysis.

    Parameters
    ----------
    player_analysis_id
        Selected member's analysis ID.
    selector_id
        Pattern ID containing the parent party analysis ID.

    Returns
    -------
    tuple
        Player result tabs and the member's standalone analysis link.
    """
    if not player_analysis_id:
        raise PreventUpdate
    try:
        saved = load_saved_party_member(selector_id["analysis_id"], player_analysis_id)
        return player_result_tabs(saved), f"/analysis/{player_analysis_id}"
    except Exception:
        logger.exception("Unable to display selected party member")
        return dmc.Alert(
            "Unable to display this player's results.", color="red"
        ), no_update
