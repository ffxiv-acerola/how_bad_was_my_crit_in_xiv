"""Calculate full party damage and optional shortened rotations sequentially."""

from collections.abc import Callable, Mapping
from math import isclose, isfinite
from time import perf_counter

from crit_app_v2.fflogs_encounters.limit_break import (
    load_limit_break_hits,
    total_limit_break_damage,
)
from crit_app_v2.game_data import JOB_SPECS
from crit_app_v2.party_analysis.calculation.calculation_settings import (
    party_calculation_settings,
)
from crit_app_v2.party_analysis.calculation.dps_distribution import (
    FOURIER_REGULARIZATION,
    calculate_party_distribution,
)
from crit_app_v2.party_analysis.calculation.kill_time import (
    iter_kill_time_distributions,
    resolve_kill_time_window,
)
from crit_app_v2.party_analysis.calculation.results import (
    PartyAnalysisResult,
    PartyCalculation,
)
from crit_app_v2.party_analysis.diagnostics import (
    PartyDiagnostics,
    distribution_metrics,
)
from crit_app_v2.party_analysis.preparation.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.calculation.player_calculation import (
    PlayerCalculation,
    calculate_player_analysis,
)
from crit_app_v2.player_analysis.calculation.rotation_table import (
    RotationTableResult,
    build_rotation_table,
)

ProgressCallback = Callable[[int, str, int | None], None]


def calculate_party_analysis(
    party: PreparedPartyAnalysis,
    diagnostics: PartyDiagnostics,
    on_progress: ProgressCallback,
    *,
    existing_rotations: Mapping[int, RotationTableResult] | None = None,
) -> PartyCalculation:
    """Load all required events, calculate players, then aggregate the party.

    Parameters
    ----------
    party
        Validated party inputs, including encounter, phase and player builds.
    diagnostics
        Diagnostic logging context for the current party analysis run.
    on_progress
        Callback receiving the number of completed player calculations, stage
        description and active player ID, or None when no player is active.
    existing_rotations
        Trusted rotation tables for any previously calculated players, keyed
        by player ID. The calculation fetches rotations from FFLogs for players
        missing from this mapping. When None, all rotations are fetched.
        Every player's damage distribution is calculated regardless of whether
        their rotation table was reused.

    Returns
    -------
    PartyCalculation
        Full-resolution player results and the combined party damage
        distribution, including shortened distributions for whole-fight kills.
        All distributions are in total-damage units, before display compaction.

    Raises
    ------
    FFLogsError
        If loading Limit Break damage fails.
    ValueError
        If rotation timing, observed damage or a calculated distribution is invalid.
    RuntimeError
        If a player clipping cannot be calculated.

    Notes
    -----
    Other rotation loading and calculation errors propagate to the caller
    after logging the failed stage.
    """
    settings = party_calculation_settings(party.encounter_level)
    prepared_players = party.player_analyses()
    rotations: dict[int, RotationTableResult] = {}
    calculations: dict[int, PlayerCalculation] = {}
    stage = "limit_break"
    player_id: int | None = None
    clipping_seconds: float | None = None
    start = perf_counter()
    diagnostics.emit(
        "calculation_started", settings=settings, regularization=FOURIER_REGULARIZATION
    )
    try:
        on_progress(0, "Loading Limit Break damage", None)
        stage_start = perf_counter()
        hits = load_limit_break_hits(party.encounter, party.phase_id)
        lb_damage = total_limit_break_damage(hits)
        diagnostics.emit(
            "limit_break_loaded",
            elapsed_seconds=perf_counter() - stage_start,
            hit_count=len(hits),
            damage=lb_damage,
        )

        stage = "rotation_loading"
        for prepared in prepared_players:
            player = prepared.player_input.player
            player_id = player.player_id
            on_progress(0, f"Loading rotation · {player.player_name}", player_id)
            stage_start = perf_counter()
            rotation = (existing_rotations or {}).get(player_id)
            reused = rotation is not None
            if rotation is None:
                rotation = build_rotation_table(prepared)
            rotations[player_id] = rotation
            diagnostics.emit(
                "rotation_loaded",
                player_id=player_id,
                job=str(player.job),
                reused=reused,
                elapsed_seconds=perf_counter() - stage_start,
            )

        stage = "fight_timing"
        player_id = None
        first = next(iter(rotations.values()))
        active_time = first.fight_dps_time
        earliest_action = min(
            rotation.fight_start_time for rotation in rotations.values()
        )
        duration = (first.fight_end_time - earliest_action) / 1000
        if (
            not isfinite(active_time)
            or active_time <= 0
            or not isfinite(duration)
            or duration <= 0
        ):
            raise ValueError("Party rotation durations must be positive and finite.")
        if any(
            rotation.fight_end_time != first.fight_end_time
            or not isclose(
                rotation.fight_dps_time, active_time, rel_tol=1e-9, abs_tol=1e-6
            )
            for rotation in rotations.values()
        ):
            raise ValueError("Party rotations must share the same fight timing.")
        window = resolve_kill_time_window(party, list(rotations.values()))
        diagnostics.emit(
            "fight_timing",
            active_dps_time=active_time,
            duration=duration,
            kill=bool(first.kill),
            kill_time_analysis=window is not None,
            first_action_spread_ms=float(
                max(rotation.fight_start_time for rotation in rotations.values())
                - earliest_action
            ),
        )
        observed_damage = lb_damage + sum(
            float(rotation.action_dps["amount"].sum()) * rotation.fight_dps_time
            for rotation in rotations.values()
        )
        if not isfinite(observed_damage) or observed_damage < 0:
            raise ValueError("Observed party damage must be finite and nonnegative.")

        stage = "player_calculation"
        for index, prepared in enumerate(prepared_players):
            player = prepared.player_input.player
            player_id = player.player_id
            on_progress(
                index,
                f"Analyzing {index + 1} of {len(prepared_players)} · {JOB_SPECS[player.job].display_name} · {player.player_name}",
                player_id,
            )
            stage_start = perf_counter()
            calculation = calculate_player_analysis(
                prepared, rotation=rotations[player_id], **settings
            )
            calculations[player_id] = calculation
            diagnostics.emit(
                "player_calculated",
                player_id=player_id,
                job=str(player.job),
                elapsed_seconds=perf_counter() - stage_start,
                points_before_trim=calculation.rotation_points_before_trim,
                points_after_trim=len(calculation.job_result.rotation_dps_support),
                discarded_mass=calculation.discarded_probability_mass,
            )

        player_id = None
        stage = "party_convolution"
        on_progress(len(prepared_players), "Combining party damage distributions", None)
        stage_start = perf_counter()
        full = calculate_party_distribution(
            [calculation.job_result for calculation in calculations.values()],
            limit_break_damage=lb_damage,
        )
        percentile = 1.0 - full.probability_diagnostics(observed_damage)
        diagnostics.emit(
            "party_convolved",
            elapsed_seconds=perf_counter() - stage_start,
            observed_damage=observed_damage,
            observed_dps=observed_damage / active_time,
            percentile=percentile,
            **distribution_metrics(full),
        )

        shortened = {}
        probabilities = {}
        if window is not None:
            stage = "kill_time"
            clip_start = perf_counter()

            def clip_started(seconds: float) -> None:
                """Track the current cutoff for progress and failure diagnostics.

                Parameters
                ----------
                seconds
                    Number of seconds removed from the full fight.
                """
                nonlocal clipping_seconds, clip_start
                clipping_seconds = seconds
                clip_start = perf_counter()
                on_progress(
                    len(prepared_players),
                    f"Analyzing kill time · {seconds:g}s shorter",
                    None,
                )

            for seconds, distribution in iter_kill_time_distributions(
                party,
                rotations,
                full,
                hits,
                settings=settings,
                on_clip_started=clip_started,
                diagnostics=diagnostics,
            ):
                shortened[seconds] = distribution
                probability = distribution.probability_diagnostics(observed_damage)
                probabilities[seconds] = probability
                cutoff = window.cutoff_timestamp_ms(seconds)
                elapsed = perf_counter() - clip_start
                diagnostics.emit(
                    "kill_time_calculated",
                    seconds_shortened=seconds,
                    cutoff_timestamp_ms=cutoff,
                    removed_lb_damage=lb_damage
                    - total_limit_break_damage(hits, cutoff_timestamp_ms=cutoff),
                    kill_probability=probability,
                    elapsed_seconds=elapsed,
                    **distribution_metrics(distribution),
                )
        diagnostics.emit(
            "calculation_completed", elapsed_seconds=perf_counter() - start
        )
        return PartyCalculation(
            calculations,
            PartyAnalysisResult(
                observed_damage,
                active_time,
                duration,
                first.kill,
                hits,
                full,
                shortened,
                percentile,
                probabilities,
            ),
        )
    except Exception as error:
        diagnostics.emit(
            "calculation_failed",
            failed_stage=stage,
            player_id=player_id,
            seconds_shortened=clipping_seconds,
            error=str(error),
        )
        raise
