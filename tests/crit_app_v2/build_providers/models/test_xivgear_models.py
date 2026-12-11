"""Tests for the XIVGear API response boundary."""

import pytest
from pydantic import ValidationError

from crit_app_v2.build_providers.models.xivgear_models import XivGearResponse


@pytest.mark.parametrize(
    ("job", "role_stats"),
    [
        ("SCH", {"mind": 4886, "spellspeed": 1985, "wdMag": 146}),
        ("PLD", {"strength": 5000, "skillspeed": 420, "wdPhys": 145, "tenacity": 420}),
        ("NIN", {"dexterity": 4000, "skillspeed": 420, "wdPhys": 145}),
        ("PCT", {"intelligence": 4500, "spellspeed": 1985, "wdMag": 146}),
    ],
    ids=["healer", "tank", "melee", "magical-ranged"],
)
def test_response_accepts_only_the_stats_needed_for_each_job(job, role_stats):
    """Accept unrelated fields and separator rows without requiring their stats."""
    response = XivGearResponse.model_validate(
        {
            "unrelated": {"anything": None},
            "sets": [
                {"isSeparator": True},
                {
                    "name": "Build",
                    "isSeparator": None,
                    "computedStats": {
                        "job": job,
                        "determination": 2390,
                        "crit": 2787,
                        "dhit": 474,
                        **role_stats,
                        **({"tenacity": "unused"} if job != "PLD" else {}),
                        "unrelated": {"anything": None},
                    },
                    "unrelated": None,
                },
            ],
        }
    )

    assert len(response.sets) == 2
    assert response.sets[0].is_separator is True
    assert response.sets[1].is_separator is False


@pytest.mark.parametrize(
    ("job", "missing"),
    [
        ("SCH", "mind"),
        ("SCH", "spellspeed"),
        ("SCH", "wdMag"),
        ("PLD", "strength"),
        ("PLD", "skillspeed"),
        ("PLD", "wdPhys"),
        ("NIN", "dexterity"),
        ("PCT", "intelligence"),
        ("SCH", "determination"),
        ("SCH", "crit"),
        ("SCH", "dhit"),
    ],
    ids=[
        "healer-main",
        "healer-speed",
        "healer-weapon",
        "tank-main",
        "tank-speed",
        "tank-weapon",
        "melee-main",
        "caster-main",
        "determination",
        "critical-hit",
        "direct-hit",
    ],
)
def test_response_requires_the_stats_used_for_the_job(job, missing):
    """Reject a missing stat only when the job's build consumes it."""
    stats = {
        "job": job,
        "mind": 4886,
        "strength": 5000,
        "dexterity": 4000,
        "intelligence": 4500,
        "spellspeed": 1985,
        "skillspeed": 420,
        "wdMag": 146,
        "wdPhys": 145,
        "tenacity": 420,
        "determination": 2390,
        "crit": 2787,
        "dhit": 474,
    }
    del stats[missing]

    with pytest.raises(ValidationError):
        XivGearResponse.model_validate({"sets": [{"name": "Build", "computedStats": stats}]})


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"sets": "not a list"},
        {"sets": [{"name": "Build"}]},
        {"sets": [{"name": "Build", "computedStats": {"job": "UNKNOWN"}}]},
        {
            "sets": [
                {
                    "name": "Build",
                    "computedStats": {
                        "job": "PLD",
                        "strength": 5000,
                        "skillspeed": 420,
                        "wdPhys": 145,
                        "determination": 2390,
                        "crit": 2787,
                        "dhit": 474,
                    },
                }
            ]
        },
        {
            "sets": [
                {
                    "name": "Build",
                    "computedStats": {
                        "job": "SCH",
                        "mind": 4886,
                        "spellspeed": 1985,
                        "wdMag": 146,
                        "determination": 2390,
                        "crit": "invalid",
                        "dhit": 474,
                    },
                }
            ]
        },
    ],
    ids=[
        "missing-sets",
        "invalid-sets",
        "missing-computed-stats",
        "unknown-job",
        "missing-tank-tenacity",
        "invalid-required-stat",
    ],
)
def test_response_rejects_missing_or_invalid_consumed_fields(payload):
    """Reject malformed response fields needed to transform a usable set."""
    with pytest.raises(ValidationError):
        XivGearResponse.model_validate(payload)
