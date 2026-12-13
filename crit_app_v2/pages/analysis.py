"""Player-analysis job-stats workbench."""

import datetime
import logging
import traceback
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import dash
import dash_mantine_components as dmc
from dash import MATCH, Input, Output, State, callback, ctx, no_update
from dash.exceptions import PreventUpdate
from pydantic import AnyHttpUrl, ValidationError

from crit_app_v2.analysis.dps_distribution import (
    PlayerDpsDistribution,
)
from crit_app_v2.analysis.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)
from crit_app_v2.analysis.player_analysis import (
    DISCRETIZATION_LEVEL_MAP,
    compute_party_bonus,
    correct_final_phase,
)
from crit_app_v2.analysis.rotation_analysis import rotation_analysis
from crit_app_v2.analysis.rotation_table import (
    build_rotation_table,
)
from crit_app_v2.analysis.saved_player_analysis import (
    SavedPlayerAnalysisError,
    load_saved_player_analysis,
)
from crit_app_v2.analysis_history import (
    build_player_history_record,
    history_from_storage,
    history_to_storage,
)
from crit_app_v2.build_providers import (
    BuildProvider,
    BuildProviderError,
    LoadedXivGearBuild,
    validate_job_stats_form,
)
from crit_app_v2.build_providers.build_dispatch import (
    load_job_build,
    validate_job_build_url,
)
from crit_app_v2.build_providers.build_reference import submitted_build_reference

# Imported for its callback registrations.
from crit_app_v2.callbacks import gearsets as _gearset_callbacks  # noqa: F401
from crit_app_v2.db.access import PlayerAnalysisAccess, update_access_table
from crit_app_v2.db.analysis_blobs import save_player_analysis_blobs
from crit_app_v2.db.encounter import load_encounter, save_encounter
from crit_app_v2.db.errors import (
    PlayerAnalysisErrorRecord,
    insert_error_player_analysis,
)
from crit_app_v2.db.player_analysis import (
    PlayerAnalysisCreationRecord,
    PlayerAnalysisRecord,
    load_player_analysis_record,
    save_player_analysis_if_new,
    search_prior_player_analyses,
)
from crit_app_v2.fflogs_encounters.encounters import fetch_encounter
from crit_app_v2.fflogs_encounters.errors import FFLogsError
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterUrl
from crit_app_v2.game_data import (
    JOB_SPECS,
    ROLE_SPECS,
    SPEED_STAT_SPEC,
    Role,
    Stats,
)
from crit_app_v2.game_data.encounters import (
    get_encounter_spec,
    is_player_analyzeable,
)
from crit_app_v2.ui.build_errors import build_error_message
from crit_app_v2.ui.fflogs_encounter import (
    encounter_title,
    encounter_to_store,
    fflogs_encounter_card,
    job_selection,
    phase_select_state,
    unsupported_encounter_message,
)
from crit_app_v2.ui.fflogs_errors import fflogs_error_message
from crit_app_v2.ui.job_stats import player_analysis_job_build
from crit_app_v2.ui.metas import (
    analysis_page_description,
    analysis_page_image_url,
    analysis_page_title,
)
from crit_app_v2.ui.player_results import (
    observed_rotation_result,
    player_result_summary,
    player_result_tabs,
    saved_rotation_result,
)

dash.register_page(
    __name__,
    path="/analysis",
    path_template="/analysis/<analysis_id>",
    name=analysis_page_title,
    title=analysis_page_title,
    description=analysis_page_description,
    image=analysis_page_image_url(),
)

logger = logging.getLogger(__name__)

_ANALYSIS_ERROR_LOGGED = (
    "There was an issue performing the analysis. "
    "This issue has been logged and will be addressed."
)
_ANALYSIS_ERROR_NOT_LOGGED = (
    "There was an issue performing the analysis. "
    "We couldn't log the issue; please try again later."
)


def layout(analysis_id: str | None = None, **_kwargs: object):
    """Render a new analysis form or load a previously saved analysis."""
    if analysis_id is not None:
        try:
            saved = load_saved_player_analysis(analysis_id)
        except Exception as error:
            logger.exception("Unable to load player analysis %s", analysis_id)
            if isinstance(error, SavedPlayerAnalysisError):
                message = (
                    _ANALYSIS_ERROR_LOGGED
                    if error.logged
                    else _ANALYSIS_ERROR_NOT_LOGGED
                )
            else:
                message = (
                    "There was an issue loading this analysis. Please try again later."
                )
            return dmc.Container(
                dmc.Alert(
                    message,
                    color="red",
                    title="Analysis unavailable",
                ),
                size="xl",
                py="xl",
            )
        if saved is None:
            return dmc.Container(
                dmc.Stack(
                    [
                        dmc.Title("404 Not Found"),
                        dmc.Text("This analysis link does not exist."),
                        dmc.Anchor("Return home", href="/"),
                    ]
                ),
                size="xl",
                py="xl",
            )
        job_build = saved.job_build
        role_build = job_build.role_build
        stats = role_build.stats
        encounter_selection = saved.encounter_selection
        encounter = encounter_selection.encounter
        player = encounter_selection.player
        rotation_result = saved_rotation_result(saved)
        update_access_table(
            PlayerAnalysisAccess(
                analysis_id=analysis_id, access_datetime=datetime.datetime.now()
            )
        )
        return dmc.Container(
            dmc.Stack(
                [
                    player_analysis_job_build(
                        job_build_url=job_build.job_build_url,
                        role=role_build.role,
                        main_stat=stats.main_stat,
                        tenacity=stats.tenacity,
                        determination=stats.determination,
                        speed_stat=stats.speed_stat,
                        critical_hit=stats.critical_hit,
                        direct_hit=stats.direct_hit,
                        weapon_damage=stats.weapon_damage,
                        apply_default_gearset=False,
                        saved_analysis_id=analysis_id,
                    ),
                    fflogs_encounter_card(
                        encounter,
                        role_build.role,
                        encounter_selection.phase_id,
                        str(player.player_id),
                    ),
                    dmc.Paper(
                        dmc.Stack(
                            [
                                player_result_summary(
                                    player_name=player.player_name,
                                    percentile=(
                                        rotation_result[1]
                                        if rotation_result is not None
                                        else None
                                    ),
                                    actual_dps=(
                                        rotation_result[0]
                                        if rotation_result is not None
                                        else None
                                    ),
                                    distribution=(
                                        saved.distribution
                                        if rotation_result is not None
                                        else None
                                    ),
                                    analysis_id=analysis_id,
                                    xivanalysis_url=(
                                        f"https://xivanalysis.com/fflogs/"
                                        f"{encounter.encounter_url.report_id}/"
                                        f"{encounter.fight_id_resolved}/{player.player_id}"
                                    ),
                                ),
                                player_result_tabs(saved),
                            ]
                        ),
                        withBorder=True,
                        shadow="sm",
                        radius="md",
                        p="xl",
                    ),
                ]
            ),
            size="xl",
            py="xl",
        )
    return dmc.Container(
        [
            player_analysis_job_build(),
            dmc.Space(),
            fflogs_encounter_card(),
        ],
        size="xl",
        py="xl",
    )


@callback(
    Output({"type": "result-interpretation-modal", "analysis_id": MATCH}, "opened"),
    Input({"type": "result-interpretation-open", "analysis_id": MATCH}, "n_clicks"),
    prevent_initial_call=True,
)
def open_result_interpretation(n_clicks: int | None) -> bool:
    """Open the result interpretation modal after the link is clicked."""
    if not n_clicks:
        raise PreventUpdate
    return True


@callback(
    Output({"type": "analysis-copy", "analysis_id": MATCH}, "value"),
    Output({"type": "analysis-copy", "analysis_id": MATCH}, "disabled"),
    Input("url", "href"),
    State({"type": "analysis-copy", "analysis_id": MATCH}, "id"),
)
def update_analysis_share_link(
    href: str | None, component_id: dict[str, str]
) -> tuple[str, bool]:
    """Build a copyable analysis URL from the current browser location."""
    if not href:
        return "", True
    try:
        parsed = urlsplit(href)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or not parsed.path.endswith(f"/analysis/{component_id['analysis_id']}")
        ):
            return "", True
    except ValueError:
        return "", True
    url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    return url, False


@callback(
    Output("main-stat-input", "label"),
    Output("speed-stat-input", "label"),
    Output("bottom-build-row", "style"),
    Input("role-select", "value"),
)
def role_stat_labels(selected_role: Role):
    """Return role-specific main/speed labels and Tenacity visibility."""
    role = Role(selected_role)
    role_spec = ROLE_SPECS[role]
    style = {"display": "block" if role_spec.requires_tenacity else "none"}
    return (
        role_spec.main_stat_label,
        SPEED_STAT_SPEC[role_spec.speed_stat].display_name,
        style,
    )


def _xiv_gear_selector_state(build: LoadedXivGearBuild):
    """Return selector options, visibility, and selected response index."""
    options = [
        {"label": set_.build_name, "value": str(set_.response_index)}
        for set_ in build.sets
    ]
    selected_index = build.build_index
    if selected_index is None and len(build.sets) == 1:
        selected_index = build.sets[0].response_index

    selected_value = str(selected_index) if selected_index is not None else None
    style = {} if len(options) > 1 else {"display": "none"}
    return options, style, selected_value


@callback(
    Output("loaded-job-build", "data"),
    Output("gearset-url", "error"),
    Output("xiv-gear-select", "data"),
    Output("xiv-gear-select", "style"),
    Output("xiv-gear-select", "value"),
    Input("gearset-url-button", "n_clicks"),
    State("gearset-url", "value"),
    prevent_initial_call=True,
)
def load_job_build_from_url(n_clicks: int | None, raw_url: str | None):
    """Load a provider build and prepare any XIVGear sheet choices."""
    if not n_clicks:
        return no_update, no_update, no_update, no_update, no_update
    if not raw_url or not raw_url.strip():
        return None, "Enter a gearset URL.", [], {"display": "none"}, None

    try:
        build_url = validate_job_build_url(raw_url)
        loaded_build = load_job_build(build_url)
    except BuildProviderError as error:
        return (
            None,
            build_error_message(error),
            [],
            {"display": "none"},
            None,
        )

    if isinstance(loaded_build, LoadedXivGearBuild):
        selector_data, selector_style, selector_value = _xiv_gear_selector_state(
            loaded_build
        )
    else:
        selector_data, selector_style, selector_value = [], {"display": "none"}, None

    return (
        loaded_build.model_dump(mode="json"),
        None,
        selector_data,
        selector_style,
        selector_value,
    )


@callback(
    Output("role-select", "value"),
    Output("main-stat-input", "value"),
    Output("determination-stat-input", "value"),
    Output("speed-stat-input", "value"),
    Output("critical-hit-stat-input", "value"),
    Output("direct-hit-stat-input", "value"),
    Output("weapon-damage-stat-input", "value"),
    Output("tenacity-stat-input", "value"),
    Input("loaded-job-build", "data"),
    Input("xiv-gear-select", "value"),
    # An initial no-update here would block the downstream form validator.
    prevent_initial_call=True,
)
def apply_loaded_job_build(
    build_data: dict[str, Any] | None, selected_index: str | None
):
    """Populate the role and stat inputs from the loaded provider data."""
    unchanged = (no_update,) * 8
    if not build_data:
        return unchanged

    provider = build_data.get("build_provider")
    if provider == BuildProvider.INTERNAL:
        # A hidden XIVGear selector must not re-apply a saved gearset.
        if "loaded-job-build.data" not in ctx.triggered_prop_ids:
            return unchanged
        stats = build_data["build_stats"]
        role = build_data["build_role"]
    elif provider == BuildProvider.XIV_GEAR:
        if selected_index is None:
            return unchanged
        try:
            response_index = int(selected_index)
        except (TypeError, ValueError):
            return unchanged

        selected_set = next(
            (
                set_data
                for set_data in build_data.get("sets", [])
                if set_data.get("response_index") == response_index
            ),
            None,
        )
        if selected_set is None:
            return unchanged
        stats = selected_set["build_stats"]
        role = build_data["build_role"]
    else:
        stats = build_data["build_stats"]
        role = build_data["build_role"]

    return (
        role,
        stats["main_stat"],
        stats["determination"],
        stats["speed_stat"],
        stats["critical_hit"],
        stats["direct_hit"],
        stats["weapon_damage"],
        stats["tenacity"],
    )


@callback(
    Output("fflogs-url-button", "disabled"),
    Output("main-stat-input", "error"),
    Output("determination-stat-input", "error"),
    Output("speed-stat-input", "error"),
    Output("critical-hit-stat-input", "error"),
    Output("direct-hit-stat-input", "error"),
    Output("weapon-damage-stat-input", "error"),
    Output("tenacity-stat-input", "error"),
    Input("role-select", "value"),
    Input("main-stat-input", "value"),
    Input("determination-stat-input", "value"),
    Input("speed-stat-input", "value"),
    Input("critical-hit-stat-input", "value"),
    Input("direct-hit-stat-input", "value"),
    Input("weapon-damage-stat-input", "value"),
    Input("tenacity-stat-input", "value"),
)
def job_build_validator(
    selected_role: Role,
    main_stat: int | None,
    determination: int | None,
    speed_stat: int | None,
    critical_hit: int | None,
    direct_hit: int | None,
    weapon_damage: int | None,
    tenacity: int | None,
):
    """Validate draft stats and map field errors to Dash callback outputs.

    The first returned value disables FFLogs submission while the form is
    incomplete or invalid; remaining values align with the stat error outputs.
    """
    stats = {
        Stats.MAIN_STAT: main_stat,
        Stats.DETERMINATION: determination,
        Stats.SPEED_STAT: speed_stat,
        Stats.CRITICAL_HIT: critical_hit,
        Stats.DIRECT_HIT: direct_hit,
        Stats.WEAPON_DAMAGE: weapon_damage,
        Stats.TENACITY: tenacity,
    }
    result = validate_job_stats_form(Role(selected_role), stats)
    return (
        not result.is_valid,
        result.errors[Stats.MAIN_STAT],
        result.errors[Stats.DETERMINATION],
        result.errors[Stats.SPEED_STAT],
        result.errors[Stats.CRITICAL_HIT],
        result.errors[Stats.DIRECT_HIT],
        result.errors[Stats.WEAPON_DAMAGE],
        result.errors[Stats.TENACITY],
    )


@callback(
    Output("loaded-encounter", "data"),
    Output("fflogs-url", "error"),
    Output("fflogs-url", "value"),
    Output("encounter-name-time", "children"),
    Output("phase-select", "data"),
    Output("phase-select", "value"),
    Output("phase-select", "style"),
    Output("job-selection", "children"),
    Input("fflogs-url-button", "n_clicks"),
    State("fflogs-url", "value"),
    State("role-select", "value"),
    prevent_initial_call=True,
)
def load_encounter_from_url(
    n_clicks: int | None, raw_url: str | None, selected_role: str
):
    """Fetch an FFLogs fight and populate the phase and job selectors."""
    if not n_clicks:
        return (no_update,) * 8

    reset_phase = ([{"value": "0", "label": "Entire Fight"}], "0", {"display": "none"})
    role = Role(selected_role)

    if not raw_url or not raw_url.strip():
        return (
            None,
            "Enter an FFLogs report URL.",
            no_update,
            "",
            *reset_phase,
            job_selection(None, role),
        )

    try:
        encounter = fetch_encounter(raw_url)
    except FFLogsError as error:
        return (
            None,
            fflogs_error_message(error),
            no_update,
            "",
            *reset_phase,
            job_selection(None, role),
        )

    if not is_player_analyzeable(encounter.encounter_id):
        return (
            None,
            unsupported_encounter_message(encounter),
            no_update,
            "",
            *reset_phase,
            job_selection(None, role),
        )

    save_encounter(encounter)

    return (
        encounter_to_store(encounter),
        None,
        str(encounter.encounter_url.build_url),
        encounter_title(encounter),
        *phase_select_state(encounter),
        job_selection(encounter, role),
    )


@callback(
    Output("job-selection", "children", allow_duplicate=True),
    Input("role-select", "value"),
    State("loaded-encounter", "data"),
    State("player-select", "value"),
    prevent_initial_call=True,
)
def restrict_players_to_role(
    selected_role: str,
    encounter_data: dict[str, Any] | None,
    selected_player: str | None,
):
    """Enable only players in the selected role, clearing a mismatched choice."""
    if not encounter_data:
        return no_update
    encounter = Encounter.model_validate(encounter_data)
    return job_selection(encounter, Role(selected_role), selected_player)


@callback(
    Output("url", "pathname", allow_duplicate=True),
    Output("player-analysis-feedback", "children"),
    Output("analysis-history-v2", "data", allow_duplicate=True),
    Input("player-analyze-button", "n_clicks"),
    State("role-select", "value"),
    State("main-stat-input", "value"),
    State("determination-stat-input", "value"),
    State("speed-stat-input", "value"),
    State("critical-hit-stat-input", "value"),
    State("direct-hit-stat-input", "value"),
    State("weapon-damage-stat-input", "value"),
    State("tenacity-stat-input", "value"),
    State("loaded-encounter", "data"),
    State("fflogs-url", "value"),
    State("phase-select", "value"),
    State("player-select", "value"),
    State("analysis-history-v2", "data"),
    State("loaded-job-build", "data"),
    State("xiv-gear-select", "value"),
    State("saved-analysis-id", "data"),
    running=[
        (Output("player-analyze-button", "disabled"), True, False),
        (Output("player-analyze-button", "loading"), True, False),
    ],
    prevent_initial_call=True,
)
def analyze_and_register_rotation(
    n_clicks: int | None,
    selected_role: str,
    main_stat_pre_bonus: int | None,
    determination: int | None,
    speed_stat: int | None,
    critical_hit: int | None,
    direct_hit: int | None,
    weapon_damage: int | None,
    tenacity: int | None,
    encounter_data: dict[str, Any] | None,
    raw_fflogs_url: str | None,
    selected_phase: str | list[str] | None,
    selected_player_id: str | None,
    analysis_history: list[dict[str, Any]] | None = None,
    loaded_build: dict[str, Any] | None = None,
    selected_build_index: str | None = None,
    saved_analysis_id: str | None = None,
) -> tuple[Any, str, Any]:
    """Validate, compute, and persist a player analysis or reuse a prior one.

    A new analysis is also recorded in the browser-local analysis history.
    """

    # Very long pre-flight check server-side

    # Things are selected
    if n_clicks is None:
        raise PreventUpdate
    if not selected_player_id:
        return no_update, "No player selected.", no_update
    if not encounter_data or not raw_fflogs_url or not raw_fflogs_url.strip():
        return no_update, "Please submit an FFLogs URL and select a player.", no_update

    # Check that the encounter data stored client side still validates
    try:
        stored_encounter = Encounter.model_validate(encounter_data)
        input_url = EncounterUrl(build_url=AnyHttpUrl(raw_fflogs_url.strip()))
    except (ValidationError, ValueError, TypeError):
        return (
            no_update,
            "Please resubmit the FFLogs URL; the encounter changed.",
            no_update,
        )

    # A successful load replaces fight=last with the resolved numeric ID.
    # Any later URL edit may leave the selectors stale, so require a resubmit.
    stored_url_fight = stored_encounter.encounter_url.fight_id
    if (
        not isinstance(stored_url_fight, int)
        or stored_url_fight != stored_encounter.fight_id_resolved
        or input_url.report_id != stored_encounter.encounter_url.report_id
        or input_url.fight_id != stored_encounter.fight_id_resolved
    ):
        return (
            no_update,
            "Please resubmit the FFLogs URL; the encounter changed.",
            no_update,
        )

    # At this point all of the client-side data is likely unchanged
    # and is valid encounter information which should have been saved to the DB.
    # Try to load the encounter information from DB once everything checks out
    try:
        encounter = load_encounter(
            stored_encounter.encounter_url.report_id,
            stored_encounter.fight_id_resolved,
        )
    except (ValidationError, ValueError):
        logger.exception(
            "Unable to load stored encounter %s fight %s",
            stored_encounter.encounter_url.report_id,
            stored_encounter.fight_id_resolved,
        )
        return (
            no_update,
            "Please resubmit the FFLogs URL; the encounter is unavailable.",
            no_update,
        )

    if encounter is None:
        return (
            no_update,
            "Please resubmit the FFLogs URL; the encounter is unavailable.",
            no_update,
        )

    # Validate player selection
    try:
        player_id = int(selected_player_id)
        role = Role(selected_role)
    except (ValueError, TypeError):
        return no_update, "Please select a player in the selected role.", no_update

    player = next(
        (person for person in encounter.players if person.player_id == player_id), None
    )
    if player is None or player.role is not role:
        return no_update, "Please select a player in the selected role.", no_update

    if isinstance(selected_phase, list):
        selected_phase = selected_phase[0] if selected_phase else None
    try:
        phase_id = int(selected_phase) if selected_phase is not None else 0
    except (TypeError, ValueError):
        return no_update, "Select a valid fight phase.", no_update

    # Ensure phase information is correct
    if phase_id < 0:
        return no_update, "Select a valid fight phase.", no_update
    phase_id = correct_final_phase(phase_id, encounter.last_phase_index)

    # Server-side validation on the job build stats
    try:
        stats = PlayerAnalysisStats.model_validate(
            {
                "job": player.job,
                "build": {
                    "role": role,
                    "stats": {
                        "main_stat": main_stat_pre_bonus,
                        "determination": determination,
                        "speed_stat": speed_stat,
                        "critical_hit": critical_hit,
                        "direct_hit": direct_hit,
                        "weapon_damage": weapon_damage,
                        "tenacity": tenacity
                        if ROLE_SPECS[role].requires_tenacity
                        else None,
                    },
                },
                "party_bonus": compute_party_bonus(encounter),
            }
        )
    except ValidationError:
        return (
            no_update,
            "The selected role and job stats are invalid. Review the build.",
            no_update,
        )

    # Encounter validation
    encounter_spec = get_encounter_spec(encounter.encounter_id)
    if encounter_spec is None:
        return (
            no_update,
            "Please resubmit the FFLogs URL; the encounter is unavailable.",
            no_update,
        )
    try:
        prepared_analysis = PreparedPlayerAnalysis(
            encounter=encounter,
            player_input=PlayerAnalysisInput(player=player, stats=stats),
            phase_id=phase_id,
            encounter_level=encounter_spec.level,
        )
    except ValidationError as error:
        if any(item["type"] == "unavailable_phase" for item in error.errors()):
            return no_update, "Select a valid fight phase.", no_update
        if any(item["type"] == "unsupported_encounter" for item in error.errors()):
            return (
                no_update,
                "Please resubmit the FFLogs URL; the encounter is unavailable.",
                no_update,
            )
        return (
            no_update,
            "The selected player and encounter data are inconsistent.",
            no_update,
        )

    build_reference = submitted_build_reference(
        loaded_build, selected_build_index, stats.build
    )
    reference_values = (
        (
            build_reference.provider,
            build_reference.url,
            build_reference.build_id,
            build_reference.index,
        )
        if build_reference
        else (None, None, None, None)
    )
    if (
        loaded_build is None
        and isinstance(saved_analysis_id, str)
        and saved_analysis_id
    ):
        saved_record = load_player_analysis_record(saved_analysis_id)
        if saved_record is not None and (
            saved_record.report_id,
            saved_record.fight_id,
            saved_record.phase_id,
            saved_record.player_id,
            saved_record.job,
            saved_record.main_stat_pre_bonus,
            saved_record.secondary_stat_pre_bonus
            if ROLE_SPECS[role].requires_tenacity
            else None,
            saved_record.determination,
            saved_record.speed,
            saved_record.critical_hit,
            saved_record.direct_hit,
            saved_record.weapon_damage,
            saved_record.delay,
        ) == (
            encounter.encounter_url.report_id,
            encounter.fight_id_resolved,
            phase_id,
            player.player_id,
            JOB_SPECS[player.job].fflogs_name,
            stats.main_stat_pre_bonus,
            stats.secondary_stat_pre_bonus,
            stats.determination,
            stats.speed_stat,
            stats.critical_hit,
            stats.direct_hit,
            stats.weapon_damage,
            stats.delay,
        ):
            reference_values = (
                saved_record.job_build_provider,
                saved_record.job_build_url,
                saved_record.job_build_id,
                saved_record.job_build_index,
            )

    # See if the analysis has been done before
    # Saved-page loading handles any required recalculation under the same ID.
    prior_analysis_id, _needs_recalculation = search_prior_player_analyses(
        prepared_analysis.encounter.encounter_url.report_id,
        prepared_analysis.encounter.fight_id_resolved,
        prepared_analysis.phase_id,
        JOB_SPECS[prepared_analysis.player_input.player.job].fflogs_name,
        prepared_analysis.player_input.player.player_id,
        prepared_analysis.player_input.stats.main_stat_pre_bonus,
        prepared_analysis.player_input.stats.secondary_stat_pre_bonus,
        prepared_analysis.player_input.stats.determination,
        prepared_analysis.player_input.stats.speed_stat,
        prepared_analysis.player_input.stats.critical_hit,
        prepared_analysis.player_input.stats.direct_hit,
        prepared_analysis.player_input.stats.weapon_damage,
        prepared_analysis.player_input.stats.delay,
        *reference_values,
    )
    if prior_analysis_id is not None:
        return f"/analysis/{prior_analysis_id}", "", no_update

    try:
        rotation = build_rotation_table(prepared_analysis)
        job_result = rotation_analysis(
            prepared_analysis,
            rotation.rotation_df,
            rotation.fight_dps_time,
            action_delta=DISCRETIZATION_LEVEL_MAP[prepared_analysis.encounter_level],
        )
        distribution = PlayerDpsDistribution.from_job_analysis(
            job_result, rotation.fight_dps_time
        )
        _, percentile = observed_rotation_result(rotation, distribution)

        analysis_id = str(uuid4())
        analysis_datetime = datetime.datetime.now()
        record = PlayerAnalysisRecord(
            analysis_id=analysis_id,
            report_id=prepared_analysis.encounter.encounter_url.report_id,
            fight_id=prepared_analysis.encounter.fight_id_resolved,
            phase_id=prepared_analysis.phase_id,
            encounter_name=rotation.fight_name,
            active_dps_time=distribution.active_dps_t,
            job=JOB_SPECS[prepared_analysis.player_input.player.job].fflogs_name,
            player_id=prepared_analysis.player_input.player.player_id,
            main_stat_pre_bonus=prepared_analysis.player_input.stats.main_stat_pre_bonus,
            main_stat=prepared_analysis.player_input.stats.main_stat,
            main_stat_type=prepared_analysis.player_input.stats.main_stat_type,
            secondary_stat_pre_bonus=prepared_analysis.player_input.stats.secondary_stat_pre_bonus,
            secondary_stat=prepared_analysis.player_input.stats.secondary_stat,
            secondary_stat_type=prepared_analysis.player_input.stats.secondary_stat_type,
            determination=prepared_analysis.player_input.stats.determination,
            speed=prepared_analysis.player_input.stats.speed_stat,
            critical_hit=prepared_analysis.player_input.stats.critical_hit,
            direct_hit=prepared_analysis.player_input.stats.direct_hit,
            weapon_damage=prepared_analysis.player_input.stats.weapon_damage,
            delay=prepared_analysis.player_input.stats.delay,
            medication_amount=-1,
            party_bonus=prepared_analysis.player_input.stats.party_bonus,
            job_build_provider=reference_values[0],
            job_build_url=reference_values[1],
            job_build_id=reference_values[2],
            job_build_index=reference_values[3],
        )

        history_record = build_player_history_record(
            analysis_id=analysis_id,
            analysis_datetime=analysis_datetime,
            log_datetime=datetime.datetime.fromtimestamp(
                rotation.fight_start_time / 1000
            ),
            encounter_id=prepared_analysis.encounter.encounter_id,
            phase_id=prepared_analysis.phase_id,
            kill_time=rotation.fight_dps_time,
            job=prepared_analysis.player_input.player.job,
            player_name=prepared_analysis.player_input.player.player_name,
            percentile=percentile,
        )

        save_player_analysis_blobs(analysis_id, rotation, distribution)
        saved_analysis_id = save_player_analysis_if_new(
            record,
            PlayerAnalysisCreationRecord(
                analysis_id=analysis_id,
                creation_ts=analysis_datetime,
            ),
        )
        if saved_analysis_id != analysis_id:
            return f"/analysis/{saved_analysis_id}", "", no_update
    except Exception as error:
        error_record = PlayerAnalysisErrorRecord(
            report_id=prepared_analysis.encounter.encounter_url.report_id,
            fight_id=prepared_analysis.encounter.fight_id_resolved,
            player_id=prepared_analysis.player_input.player.player_id,
            encounter_id=prepared_analysis.encounter.encounter_id,
            encounter_name=prepared_analysis.encounter.encounter_name,
            phase_id=prepared_analysis.phase_id,
            job=JOB_SPECS[prepared_analysis.player_input.player.job].fflogs_name,
            player_name=prepared_analysis.player_input.player.player_name,
            main_stat_pre_bonus=prepared_analysis.player_input.stats.main_stat_pre_bonus,
            main_stat=prepared_analysis.player_input.stats.main_stat,
            main_stat_type=prepared_analysis.player_input.stats.main_stat_type,
            secondary_stat_pre_bonus=prepared_analysis.player_input.stats.secondary_stat_pre_bonus,
            secondary_stat=prepared_analysis.player_input.stats.secondary_stat,
            secondary_stat_type=prepared_analysis.player_input.stats.secondary_stat_type,
            determination=prepared_analysis.player_input.stats.determination,
            speed=prepared_analysis.player_input.stats.speed_stat,
            critical_hit=prepared_analysis.player_input.stats.critical_hit,
            direct_hit=prepared_analysis.player_input.stats.direct_hit,
            weapon_damage=prepared_analysis.player_input.stats.weapon_damage,
            delay=prepared_analysis.player_input.stats.delay,
            medication_amount=-1,
            party_bonus=prepared_analysis.player_input.stats.party_bonus,
            error_message=str(error),
            traceback=traceback.format_exc(),
        )
        try:
            insert_error_player_analysis(error_record)
        except Exception:
            logger.exception("Unable to record player analysis failure")
            return (
                no_update,
                _ANALYSIS_ERROR_NOT_LOGGED,
                no_update,
            )
        return no_update, _ANALYSIS_ERROR_LOGGED, no_update

    history = history_to_storage(
        history_from_storage(analysis_history).upsert(history_record)
    )
    return (
        f"/analysis/{analysis_id}",
        f"Analysis complete ({percentile:.1%}).",
        history,
    )
