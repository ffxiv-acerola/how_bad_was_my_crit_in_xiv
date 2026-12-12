"""Tests for selecting a provider reference at the analysis boundary."""

import pytest

from crit_app_v2.build_providers.build_reference import submitted_build_reference
from crit_app_v2.build_providers.models import ValidatedRoleBuild


@pytest.fixture
def submitted():
    """Build validated Tank stats matching the loaded-provider fixtures."""
    return ValidatedRoleBuild.model_validate(
        {
            "role": "Tank",
            "stats": {
                "main_stat": 4000,
                "determination": 1500,
                "speed_stat": 400,
                "critical_hit": 2000,
                "direct_hit": 1000,
                "weapon_damage": 100,
                "tenacity": 500,
            },
        }
    )


@pytest.fixture
def loaded(submitted):
    """Return representative loaded Etro and XIVGear browser-store data."""
    stats = submitted.stats.model_dump()
    return {
        "etro": {
            "build_provider": "etro.gg",
            "build_url": {"build_url": "https://etro.gg/gearset/1dde8dd8-0953-4760-a5a4-1710a023f064"},
            "build_id": "1dde8dd8-0953-4760-a5a4-1710a023f064",
            "build_name": "Test",
            "build_role": "Tank",
            "build_stats": stats,
        },
        "xiv": {
            "build_provider": "xivgear.app",
            "build_url": {"build_url": "https://xivgear.app/?page=bis%7Ctest"},
            "build_index": None,
            "build_role": "Tank",
            "sets": [
                {"response_index": 2, "build_name": "Test", "build_stats": stats},
            ],
        },
    }


@pytest.mark.parametrize("provider", ["etro", "xiv"], ids=["etro", "xivgear"])
def test_matching_loaded_build_keeps_provider_reference(loaded, submitted, provider):
    """Keep the matching URL and the selected response-relative XIVGear index."""
    ref = submitted_build_reference(loaded[provider], "2", submitted)
    assert ref is not None
    assert ref.url == loaded[provider]["build_url"]["build_url"]
    assert ref.index == (2 if provider == "xiv" else None)


@pytest.mark.parametrize(
    "case",
    ["modified-stats", "wrong-role", "bad-index", "bad-provider-url", "internal", "malformed"],
    ids=["modified-stats", "wrong-role", "bad-index", "bad-provider-url", "internal", "malformed"],
)
def test_unmatched_or_invalid_build_has_no_reference(loaded, submitted, case):
    """Do not attribute edited or invalid browser state to an external build."""
    build = loaded["xiv"]
    index = "2"
    if case == "modified-stats":
        build["sets"][0]["build_stats"]["critical_hit"] += 1
    elif case == "wrong-role":
        build["build_role"] = "Healer"
    elif case == "bad-index":
        index = "1"
    elif case == "bad-provider-url":
        build["build_url"]["build_url"] = "https://etro.gg/gearset/1dde8dd8-0953-4760-a5a4-1710a023f064"
    elif case == "internal":
        build["build_provider"] = "internal"
    else:
        build = {"build_provider": "xivgear.app"}
    assert submitted_build_reference(build, index, submitted) is None
