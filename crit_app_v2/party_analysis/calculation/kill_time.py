"""Resolve whole-fight kill-time windows from completed player rotations."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from math import isclose, isfinite
from time import perf_counter

from crit_app_v2.fflogs_encounters.limit_break import (
    LimitBreakHit,
    total_limit_break_damage,
)
from crit_app_v2.party_analysis.calculation.calculation_settings import (
    PartyCalculationSettings,
    party_calculation_settings,
)
from crit_app_v2.party_analysis.calculation.dps_distribution import (
    PartyDamageDistribution,
    calculate_party_distribution,
    deconvolve_clipped_distribution,
)
from crit_app_v2.party_analysis.diagnostics import PartyDiagnostics
from crit_app_v2.party_analysis.preparation.models import (
    PreparedPartyAnalysis,
    RotationTiming,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import (
    JobAnalysisResult,
    prepare_rotation_result,
)
from crit_app_v2.player_analysis.calculation.rotation_analysis import rotation_analysis
from crit_app_v2.player_analysis.calculation.rotation_table import RotationTableResult

# Shortened fight durations in seconds, shared by clipping and result generation.
KILL_TIME_CLIPS_SECONDS = (2.5, 5.0, 7.5, 10.0)


@dataclass(frozen=True)
class KillTimeWindow:
    """Whole-fight endpoint in absolute milliseconds."""

    end_timestamp_ms: float

    def cutoff_timestamp_ms(self, seconds_shortened: float) -> float:
        """Return the shared event cutoff for a shortened fight, in milliseconds."""
        if not isfinite(seconds_shortened) or seconds_shortened <= 0:
            raise ValueError("The shortened duration must be a positive finite value.")
        return self.end_timestamp_ms - seconds_shortened * 1000


def resolve_kill_time_window(
    party: PreparedPartyAnalysis, rotations: Sequence[RotationTiming]
) -> KillTimeWindow | None:
    """Return the recorded fight end for whole-fight kills only.

    Phase analyses and wipes return None. Inconsistent kill flags or kill
    endpoints among players indicate invalid rotation timing.
    """
    if not party.perform_kill_time_analysis(rotations):
        return None
    end = rotations[0].fight_end_time
    if not isfinite(end) or any(
        rotation.fight_end_time != end for rotation in rotations
    ):
        raise ValueError("Player rotations must have the same finite fight end.")
    return KillTimeWindow(end)


def iter_kill_time_distributions(
    party: PreparedPartyAnalysis,
    rotations: Mapping[int, RotationTableResult],
    full: PartyDamageDistribution,
    limit_break_hits: tuple[LimitBreakHit, ...],
    *,
    settings: PartyCalculationSettings | None = None,
    on_clip_started: Callable[[float], None] | None = None,
    diagnostics: PartyDiagnostics | None = None,
) -> Iterator[tuple[float, PartyDamageDistribution]]:
    """Calculate shortened party damage PDFs from existing full rotations.

    Parameters
    ----------
    party
        Prepared party with validated player builds.
    rotations
        Full rotation tables keyed by trusted player ID.
    full
        Full party distribution including LB damage.
    limit_break_hits
        Eligible absolute-timestamped LB hits used in the full distribution.
    settings
        Same sampling settings used for the full player calculations. Defaults
        to the shared party settings for the encounter level.
    on_clip_started
        Optional notification before each shortened rotation calculation.
    diagnostics
        Optional structured logger for clipping stage timings and Fourier mass
        corrections.

    Yields
    ------
    tuple[float, PartyDamageDistribution]
        Seconds shortened and the corresponding total-damage PDF, one cutoff
        at a time. Phase analyses and wipes yield nothing.

    Raises
    ------
    ValueError
        If the fight timing, sampling grid or deconvolution is invalid.
    RuntimeError
        If a player's clipped rotation or damage PDF cannot be calculated.
    """
    window = resolve_kill_time_window(party, list(rotations.values()))
    if window is None:
        return

    if settings is None:
        settings = party_calculation_settings(party.encounter_level)
    if not isclose(
        float(full.support[1] - full.support[0]),
        settings["rotation_step"],
        rel_tol=1e-9,
        abs_tol=1e-8,
    ):
        raise ValueError("Full party distribution must use the clipping sampling grid.")
    prepared_players = party.player_analyses()
    full_lb = total_limit_break_damage(limit_break_hits)
    earliest_action = min(rotation.fight_start_time for rotation in rotations.values())
    for seconds in KILL_TIME_CLIPS_SECONDS:
        cutoff = window.cutoff_timestamp_ms(seconds)
        if cutoff <= earliest_action:
            continue
        if on_clip_started is not None:
            on_clip_started(seconds)
        started = perf_counter()
        clippings: list[JobAnalysisResult] = []
        for prepared in prepared_players:
            player_id = prepared.player_input.player.player_id
            rotation = rotations[player_id]
            try:
                tail = rotation.make_rotation_df(
                    rotation.actions_df, t_end_clip=seconds, return_clipped=True
                )
                if tail is None or tail.empty:
                    continue
                result = rotation_analysis(
                    prepared,
                    tail,
                    **settings,
                    compute_mgf=False,
                )
                _ = prepare_rotation_result(result)
            except Exception as error:
                raise RuntimeError(
                    f"Unable to calculate {seconds:g}s clipping for player {player_id}."
                ) from error
            clippings.append(result)
        calculated = perf_counter()
        clipping = calculate_party_distribution(clippings) if clippings else None
        clippings.clear()
        removed_lb = full_lb - total_limit_break_damage(
            limit_break_hits, cutoff_timestamp_ms=cutoff
        )
        convolved = perf_counter()
        distribution = deconvolve_clipped_distribution(
            full,
            clipping,
            removed_limit_break_damage=removed_lb,
            emit_diagnostic=partial(diagnostics.emit, seconds_shortened=seconds)
            if diagnostics is not None
            else None,
        )
        if diagnostics is not None:
            diagnostics.emit(
                "kill_time_stages",
                seconds_shortened=seconds,
                clipping_seconds=calculated - started,
                tail_convolution_seconds=convolved - calculated,
                deconvolution_seconds=perf_counter() - convolved,
            )
        yield seconds, distribution
