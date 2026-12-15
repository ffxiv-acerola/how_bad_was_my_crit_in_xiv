"""Tests for role-aware job-stat form labels."""

import dash_mantine_components as dmc
import pytest

from crit_app_v2.fflogs_encounters.models import EncounterPlayer
from crit_app_v2.game_data import STAT_INPUTS, Job, Role, Stats
from crit_app_v2.ui.job_stats import player_analysis_job_build, stat_input
from crit_app_v2.ui.party_builds import _player_build, quick_build_input


def test_job_stat_inputs_have_labels_for_every_role():
    """Render a non-empty label for each stat input under every role."""
    for role in Role:
        for stat, limits in STAT_INPUTS.items():
            component = stat_input(
                value=None,
                stat_input=limits,
                role=role,
                input_id=f"{role.value}-{stat.value}",
            )
            assert component.label.strip()


def test_role_aware_main_and_speed_stat_labels():
    """Use role metadata for the dynamic main-stat and speed labels."""
    healer_main = stat_input(None, STAT_INPUTS[Stats.MAIN_STAT], Role.HEALER, "healer-main")
    healer_speed = stat_input(None, STAT_INPUTS[Stats.SPEED_STAT], Role.HEALER, "healer-speed")
    melee_main = stat_input(None, STAT_INPUTS[Stats.MAIN_STAT], Role.MELEE, "melee-main")

    assert healer_main.label == "Mind"
    assert healer_speed.label == "Spell speed"
    assert melee_main.label == "Strength/Dexterity"


@pytest.mark.parametrize(
    ("job", "expected"), [(Job.NINJA, "Dexterity"), (Job.DRAGOON, "Strength")], ids=["ninja", "dragoon"]
)
def test_party_player_main_stat_label_matches_job(job, expected):
    """Label each player's main stat using the selected encounter job."""
    player = EncounterPlayer(
        player_name="Test", player_server="Server", player_id=1, pet_ids=(), job=job, role=Role.MELEE
    )
    inputs = [item for item in _player_build(player)._traverse() if isinstance(item, dmc.NumberInput)]
    main = next(item for item in inputs if item.id["stat"] == Stats.MAIN_STAT.value)
    assert main.label == expected


@pytest.mark.parametrize(
    ("builder", "button_id"),
    [(player_analysis_job_build, "job-stats-info"), (quick_build_input, "party-job-stats-info")],
    ids=["player", "party"],
)
def test_job_stats_guidance_is_in_accessible_info_tooltip(builder, button_id):
    """Expose shared stat-entry guidance with a labeled info button on both forms."""
    component = builder()
    info_button = next(item for item in component._traverse() if getattr(item, "id", None) == button_id)
    tooltip = next(
        item for item in component._traverse() if isinstance(item, dmc.Tooltip) and item.children is info_button
    )

    assert info_button.to_plotly_json()["props"]["buttonProps"]["aria-label"] == "Job stat input guidance"
    assert isinstance(tooltip.label, dmc.List)
