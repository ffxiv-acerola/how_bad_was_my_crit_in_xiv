"""Tests for role-aware job-stat form labels."""

import dash_mantine_components as dmc

from crit_app_v2.game_data import STAT_INPUTS, Role, Stats
from crit_app_v2.ui.job_stats import _stat_input, player_analysis_job_build


def test_job_stat_inputs_have_labels_for_every_role():
    """Render a non-empty label for each stat input under every role."""
    for role in Role:
        for stat, stat_input in STAT_INPUTS.items():
            component = _stat_input(
                value=None,
                stat_input=stat_input,
                role=role,
                input_id=f"{role.value}-{stat.value}",
            )
            assert component.label.strip()


def test_role_aware_main_and_speed_stat_labels():
    """Use role metadata for the dynamic main-stat and speed labels."""
    healer_main = _stat_input(None, STAT_INPUTS[Stats.MAIN_STAT], Role.HEALER, "healer-main")
    healer_speed = _stat_input(None, STAT_INPUTS[Stats.SPEED_STAT], Role.HEALER, "healer-speed")
    melee_main = _stat_input(None, STAT_INPUTS[Stats.MAIN_STAT], Role.MELEE, "melee-main")

    assert healer_main.label == "Mind"
    assert healer_speed.label == "Spell speed"
    assert melee_main.label == "Strength/Dexterity"


def test_job_stats_guidance_is_in_accessible_info_tooltip():
    """Show stat-entry guidance in a labeled info tooltip, not inline text."""
    component = player_analysis_job_build()
    info_button = next(item for item in component._traverse() if getattr(item, "id", None) == "job-stats-info")
    tooltip = next(
        item for item in component._traverse() if isinstance(item, dmc.Tooltip) and item.children is info_button
    )

    assert info_button.to_plotly_json()["props"]["buttonProps"]["aria-label"] == "Job stat input guidance"
    assert isinstance(tooltip.label, dmc.List)
