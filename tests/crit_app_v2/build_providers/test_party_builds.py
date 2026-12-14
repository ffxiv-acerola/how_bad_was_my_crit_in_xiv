"""Behavior of independent party gearset loading."""

from uuid import UUID

import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.build_providers import BuildErrorCategory, BuildProviderError
from crit_app_v2.build_providers.models import BuildUrl, LoadedEtroBuild, LoadedXivGearBuild, RoleBuildStatsModel
from crit_app_v2.build_providers.models.xivgear_models import LoadedXivGearSet
from crit_app_v2.build_providers.party_builds import PartyBuildIssueKind, fetch_party_builds
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer, EncounterUrl
from crit_app_v2.game_data import Job, Role


@pytest.fixture
def party():
    """Provide two trusted melee players with independent IDs."""
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=(),
        players=tuple(
            EncounterPlayer(
                player_name=name, player_server="Server", player_id=number, pet_ids=(), job=Job.NINJA, role=Role.MELEE
            )
            for number, name in [(1, "First"), (2, "Second")]
        ),
        limit_break=None,
    )


@pytest.fixture
def stats():
    """Create valid normalized non-tank provider stats."""
    return RoleBuildStatsModel(
        main_stat=4000,
        determination=1000,
        speed_stat=500,
        critical_hit=2000,
        direct_hit=1000,
        weapon_damage=100,
        tenacity=None,
    )


def test_empty_rows_skip_loading_and_failures_do_not_stop_later_rows(monkeypatch, party, stats):
    """Ignore blanks and retain a success after a provider error."""
    calls = []
    url = "https://etro.gg/gearset/8b8a1224-e6bd-4b65-a5dc-a00967f3de77"
    loaded = LoadedEtroBuild(
        build_url=BuildUrl(build_url=AnyHttpUrl(url)),
        build_id=UUID("8b8a1224-e6bd-4b65-a5dc-a00967f3de77"),
        build_name="Test",
        build_role=Role.MELEE,
        build_stats=stats,
    )

    def load(build_url):
        calls.append(str(build_url.build_url))
        if len(calls) == 1:
            raise BuildProviderError(BuildErrorCategory.PROVIDER_UNAVAILABLE)
        return loaded

    monkeypatch.setattr("crit_app_v2.build_providers.party_builds.load_job_build", load)
    result = fetch_party_builds(
        party,
        [
            {"player_id": 99, "gearset_url": "  "},
            {"player_id": 1, "gearset_url": url},
            {"player_id": 2, "gearset_url": url},
        ],
    )
    assert len(calls) == 2
    assert result.issues[0].kind is PartyBuildIssueKind.PROVIDER
    assert result.issues[0].player_name == "First"
    assert result.successes[0].player_id == 2
    assert result.successes[0].build.stats == stats


@pytest.mark.parametrize(
    "case",
    ["unselected", "mismatch", "invalid-stats", "selected"],
    ids=["sheet-needs-selection", "wrong-role", "invalid-stats", "selected-set"],
)
def test_xivgear_selection_role_and_stats(monkeypatch, party, stats, case):
    """Accept a selected valid set and classify incomplete or unsuitable builds."""
    url = BuildUrl(build_url=AnyHttpUrl("https://xivgear.app/?page=bis%7Cnin%7Ccurrent"))
    actual_stats = stats.model_copy(update={"main_stat": 1}) if case == "invalid-stats" else stats
    sheet = LoadedXivGearBuild(
        build_url=url,
        build_index=None if case == "unselected" else 2,
        build_role=Role.HEALER if case == "mismatch" else Role.MELEE,
        sets=[LoadedXivGearSet(response_index=2, build_name="Chosen", build_stats=actual_stats)],
    )
    monkeypatch.setattr("crit_app_v2.build_providers.party_builds.load_job_build", lambda _: sheet)
    result = fetch_party_builds(party, [{"player_id": 1, "gearset_url": str(url.build_url)}])
    if case == "selected":
        assert result.successes[0].selected_index == 2
        assert not result.issues
    else:
        assert not result.successes
        assert (
            result.issues[0].kind
            is {
                "unselected": PartyBuildIssueKind.SET_REQUIRED,
                "mismatch": PartyBuildIssueKind.ROLE_MISMATCH,
                "invalid-stats": PartyBuildIssueKind.INVALID_STATS,
            }[case]
        )


def test_unknown_and_duplicate_player_rows_do_not_fetch(monkeypatch, party):
    """Reject rows that cannot be associated with one trusted player."""
    monkeypatch.setattr(
        "crit_app_v2.build_providers.party_builds.load_job_build", lambda _: pytest.fail("Unexpected provider call")
    )
    result = fetch_party_builds(
        party,
        [
            {"player_id": 1, "gearset_url": "url"},
            {"player_id": 1, "gearset_url": "url"},
            {"player_id": 99, "gearset_url": "url"},
        ],
    )
    assert len(result.issues) == 3
    assert all(issue.kind is PartyBuildIssueKind.INVALID_ROW for issue in result.issues)


def test_invalid_url_is_classified_and_next_row_is_examined(monkeypatch, party):
    """Return safe provider errors for invalid URLs without stopping the batch."""
    monkeypatch.setattr(
        "crit_app_v2.build_providers.party_builds.load_job_build",
        lambda _: pytest.fail("Unexpected provider call"),
    )
    result = fetch_party_builds(
        party,
        [{"player_id": 1, "gearset_url": "not a URL"}, {"player_id": 2, "gearset_url": "https://example.com"}],
    )
    assert len(result.issues) == 2
    assert all(issue.provider_error.category is BuildErrorCategory.INVALID_URL for issue in result.issues)
