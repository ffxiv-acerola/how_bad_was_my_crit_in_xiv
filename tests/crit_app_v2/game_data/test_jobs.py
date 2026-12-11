"""Tests for job reference data and build-provider abbreviations."""

import pytest

from crit_app_v2.game_data import MAIN_STAT_SPEC, ROLE_SPECS
from crit_app_v2.game_data.jobs import JOB_SPECS, Job


@pytest.mark.parametrize(
    ("job", "spec"),
    JOB_SPECS.items(),
    ids=[job.name.lower() for job in JOB_SPECS],
)
def test_job_resolves_provider_abbreviations(job, spec):
    """Resolve each job from its provider abbreviations."""
    assert spec.job is job
    assert Job(spec.etro_name) is job
    assert Job(spec.xivgear_name) is job
    assert spec.fflogs_name == job.value
    assert spec.role in ROLE_SPECS
    assert spec.main_stat in MAIN_STAT_SPEC


def test_job_does_not_resolve_unknown_abbreviation():
    """Reject abbreviations that do not identify a job."""
    with pytest.raises(ValueError):
        Job("UNKNOWN")


def test_icon_glyphs_match_supported_font_classes():
    """Keep each job's icon glyph aligned with the supported icon-font classes."""
    expected_glyphs = {
        Job.WHITE_MAGE: "whm",
        Job.SCHOLAR: "sch",
        Job.ASTROLOGIAN: "ast",
        Job.SAGE: "sge",
        Job.PALADIN: "pld",
        Job.WARRIOR: "war",
        Job.DARK_KNIGHT: "drk",
        Job.GUNBREAKER: "gnb",
        Job.DRAGOON: "drg",
        Job.REAPER: "rpr",
        Job.MONK: "mnk",
        Job.SAMURAI: "sam",
        Job.NINJA: "nin",
        Job.VIPER: "vpr",
        Job.BARD: "brd",
        Job.MACHINIST: "mch",
        Job.DANCER: "dnc",
        Job.BLACK_MAGE: "blm",
        Job.SUMMONER: "smn",
        Job.RED_MAGE: "rdm",
        Job.PICTOMANCER: "pct",
    }

    assert {job: spec.icon_glyph for job, spec in JOB_SPECS.items()} == expected_glyphs
