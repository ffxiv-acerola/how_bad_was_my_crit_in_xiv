"""Tests for role-specific construction of player rotation analysis."""

from typing import Any

import pandas as pd
import pytest

from crit_app_v2.game_data import Job, Role
from crit_app_v2.player_analysis.calculation.rotation_analysis import rotation_analysis


class _FakeJobAnalysis:
    """Capture rotation attachment options in role-dispatch tests."""

    def __init__(self, role_name: str, **kwargs: Any) -> None:
        self.role_name = role_name
        self.kwargs = kwargs

    def attach_rotation(self, rotation_df: pd.DataFrame, analysis_time: float, **kwargs: Any) -> None:
        """Store the supplied rotation inputs for test assertions."""
        self.rotation_df = rotation_df
        self.analysis_time = analysis_time
        self.rotation_options = kwargs


@pytest.mark.parametrize(
    "role,job,expected",
    [
        (Role.HEALER, Job.WHITE_MAGE, "healer"),
        (Role.TANK, Job.WARRIOR, "tank"),
        (Role.MAGICAL_RANGED, Job.BLACK_MAGE, "magical"),
        (Role.MELEE, Job.DRAGOON, "melee"),
        (Role.PHYSICAL_RANGED, Job.BARD, "physical"),
    ],
    ids=["healer", "tank", "magical-ranged", "melee", "physical-ranged"],
)
def test_rotation_analysis_dispatches_by_validated_role(
    monkeypatch: pytest.MonkeyPatch,
    make_prepared,
    role: Role,
    job: Job,
    expected: str,
) -> None:
    """Construct the matching stats job and attach its rotation data."""
    import crit_app_v2.player_analysis.calculation.rotation_analysis as module

    for role_name, class_name in (
        ("healer", "Healer"),
        ("tank", "Tank"),
        ("magical", "MagicalRanged"),
        ("melee", "Melee"),
        ("physical", "PhysicalRanged"),
    ):
        monkeypatch.setattr(
            module,
            class_name,
            lambda *args, _role_name=role_name, **kwargs: _FakeJobAnalysis(_role_name, **kwargs),
        )
    rotation_df = pd.DataFrame({"action": ["test"]})

    result = rotation_analysis(make_prepared(role, job), rotation_df, 95.0)

    assert result.role_name == expected
    assert result.rotation_df is rotation_df
    assert result.analysis_time == 95.0
    assert result.rotation_options["action_delta"] == 10


_MAIN_STAT_KWARG = {
    Role.HEALER: "mind",
    Role.TANK: "strength",
    Role.MAGICAL_RANGED: "intelligence",
    Role.MELEE: "main_stat",
    Role.PHYSICAL_RANGED: "dexterity",
}


@pytest.mark.parametrize(
    ("role", "job"),
    [
        (Role.HEALER, Job.WHITE_MAGE),
        (Role.HEALER, Job.SCHOLAR),
        (Role.TANK, Job.WARRIOR),
        (Role.MAGICAL_RANGED, Job.BLACK_MAGE),
        (Role.MAGICAL_RANGED, Job.SUMMONER),
        (Role.MELEE, Job.DRAGOON),
        (Role.PHYSICAL_RANGED, Job.BARD),
    ],
    ids=["healer", "scholar", "tank", "magical-ranged", "summoner", "melee", "physical-ranged"],
)
def test_job_analysis_receives_the_prepared_stats(
    monkeypatch: pytest.MonkeyPatch, make_prepared, role: Role, job: Job
) -> None:
    """Pass the party-bonused main stat, the pre-bonus attack power, delay and level to the analyzer."""
    import crit_app_v2.player_analysis.calculation.rotation_analysis as module

    captured: list[_FakeJobAnalysis] = []

    def factory(*_args: Any, **kwargs: Any) -> _FakeJobAnalysis:
        captured.append(_FakeJobAnalysis("fake", **kwargs))
        return captured[-1]

    for class_name in ("Healer", "Tank", "MagicalRanged", "Melee", "PhysicalRanged"):
        monkeypatch.setattr(module, class_name, factory)
    prepared = make_prepared(role, job)
    stats = prepared.player_input.stats

    rotation_analysis(prepared, pd.DataFrame(), 95.0)

    kwargs = captured[0].kwargs
    assert kwargs[_MAIN_STAT_KWARG[role]] == stats.main_stat
    assert kwargs["pet_attack_power"] == stats.main_stat_pre_bonus
    assert kwargs["det"] == stats.determination
    assert kwargs["weapon_damage"] == stats.weapon_damage
    assert kwargs["delay"] == stats.delay
    assert kwargs["level"] == prepared.encounter_level
    if role is Role.TANK:
        assert kwargs["tenacity"] == stats.tenacity
    if role in (Role.HEALER, Role.MAGICAL_RANGED):
        assert kwargs["strength"] == (stats.secondary_stat or 0)


def test_rotation_options_are_passed_through(monkeypatch: pytest.MonkeyPatch, make_prepared) -> None:
    """Forward the discretization and MGF options to ``attach_rotation``."""
    import crit_app_v2.player_analysis.calculation.rotation_analysis as module

    monkeypatch.setattr(module, "Melee", lambda *_a, **kwargs: _FakeJobAnalysis("melee", **kwargs))

    result = rotation_analysis(
        make_prepared(Role.MELEE, Job.DRAGOON),
        pd.DataFrame(),
        95.0,
        rotation_delta=7,
        rotation_step=0.25,
        action_delta=3,
        compute_mgf=True,
    )

    assert result.rotation_options == {
        "rotation_delta": 7,
        "rotation_pdf_step": 0.25,
        "action_delta": 3,
        "purge_action_moments": True,
        "compute_mgf": True,
    }
