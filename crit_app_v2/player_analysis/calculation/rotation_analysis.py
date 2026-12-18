"""Construct role-specific DPS analyses from prepared player inputs."""

from typing import cast

import pandas as pd
from ffxiv_stats.jobs import Healer, MagicalRanged, Melee, PhysicalRanged, Tank

from crit_app_v2.game_data import Role
from crit_app_v2.player_analysis.calculation.calculation_settings import (
    player_calculation_settings,
)
from crit_app_v2.player_analysis.calculation.dps_distribution import JobAnalysisResult
from crit_app_v2.player_analysis.preparation.models import PreparedPlayerAnalysis


def rotation_analysis(
    prepared: PreparedPlayerAnalysis,
    rotation_df: pd.DataFrame,
    analysis_time: float,
    *,
    rotation_delta: int | None = None,
    rotation_step: float | None = None,
    action_delta: int | None = None,
    compute_mgf: bool = False,
    retain_action_moments: bool = False,
) -> JobAnalysisResult:
    """Calculate DPS statistics for a prepared player's rotation.

    Parameters
    ----------
    prepared
        Validated player, encounter, and build analysis context.
    rotation_df
        Aggregated action rotation from ``fflogs_rotation.RotationTable``.
    analysis_time
        Fight time in seconds passed to the rotation analyzer.
    rotation_delta, rotation_step, action_delta
        Overrides for the rotation and action discretization and PDF sampling.
        Omitted values use the encounter level's player calculation settings.
    compute_mgf
        Whether to compute the moment-generating function.
    retain_action_moments
        Preserve action-level moments on the result.

    Returns
    -------
    object
        Role-specific ``ffxiv_stats`` job analysis with attached rotation data.

    Raises
    ------
    ValueError
        If the rotation role is unsupported.
    """
    settings = player_calculation_settings(prepared.encounter_level)
    stats = prepared.player_input.stats
    # ffxiv_stats requires Strength for these roles even though their auto
    # attacks are excluded. Pet damage uses the separate pet_attack_power.
    match stats.role:
        case Role.HEALER:
            job_analysis = Healer(
                mind=stats.main_stat,
                strength=0,
                det=stats.determination,
                spell_speed=stats.speed_stat,
                crit_stat=stats.critical_hit,
                dh_stat=stats.direct_hit,
                weapon_damage=stats.weapon_damage,
                delay=stats.delay,
                pet_attack_power=stats.main_stat_pre_bonus,
                level=prepared.encounter_level,
            )
        case Role.TANK:
            if stats.tenacity is None:
                raise ValueError("Tank rotation analysis requires Tenacity.")
            job_analysis = Tank(
                strength=stats.main_stat,
                det=stats.determination,
                skill_speed=stats.speed_stat,
                tenacity=stats.tenacity,
                crit_stat=stats.critical_hit,
                dh_stat=stats.direct_hit,
                weapon_damage=stats.weapon_damage,
                delay=stats.delay,
                job=prepared.player_input.player.job.value,
                pet_attack_power=stats.main_stat_pre_bonus,
                level=prepared.encounter_level,
            )
        case Role.MAGICAL_RANGED:
            job_analysis = MagicalRanged(
                intelligence=stats.main_stat,
                strength=0,
                det=stats.determination,
                spell_speed=stats.speed_stat,
                crit_stat=stats.critical_hit,
                dh_stat=stats.direct_hit,
                weapon_damage=stats.weapon_damage,
                delay=stats.delay,
                pet_attack_power=stats.main_stat_pre_bonus,
                level=prepared.encounter_level,
            )
        case Role.MELEE:
            job_analysis = Melee(
                main_stat=stats.main_stat,
                det=stats.determination,
                skill_speed=stats.speed_stat,
                crit_stat=stats.critical_hit,
                dh_stat=stats.direct_hit,
                weapon_damage=stats.weapon_damage,
                delay=stats.delay,
                job=prepared.player_input.player.job.value,
                pet_attack_power=stats.main_stat_pre_bonus,
                level=prepared.encounter_level,
            )
        case Role.PHYSICAL_RANGED:
            job_analysis = PhysicalRanged(
                dexterity=stats.main_stat,
                det=stats.determination,
                skill_speed=stats.speed_stat,
                crit_stat=stats.critical_hit,
                dh_stat=stats.direct_hit,
                weapon_damage=stats.weapon_damage,
                delay=stats.delay,
                pet_attack_power=stats.main_stat_pre_bonus,
                level=prepared.encounter_level,
            )
        case _:
            raise ValueError(f"Unsupported player-analysis role: {stats.role!r}.")

    job_analysis.attach_rotation(
        rotation_df,
        analysis_time,
        rotation_delta=settings["rotation_delta"]
        if rotation_delta is None
        else rotation_delta,
        rotation_pdf_step=settings["rotation_step"]
        if rotation_step is None
        else rotation_step,
        action_delta=settings["action_delta"] if action_delta is None else action_delta,
        purge_action_moments=not retain_action_moments,
        compute_mgf=compute_mgf,
    )
    return cast(JobAnalysisResult, cast(object, job_analysis))
