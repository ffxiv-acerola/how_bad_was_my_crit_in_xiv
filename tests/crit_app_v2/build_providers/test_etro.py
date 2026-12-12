"""Tests for the Etro HTTP API adapter."""

import json

import pytest
import requests
from pydantic import AnyHttpUrl

from crit_app_v2.build_providers.errors import BuildErrorCategory, BuildProviderError
from crit_app_v2.build_providers.etro import (
    _list_gearset,
    _process_etro_id,
    _process_etro_stats,
    load_etro_build,
)
from crit_app_v2.build_providers.models import BuildProvider, BuildUrl, EtroBuildResponse
from crit_app_v2.game_data import Role


def test_list_gearset_fetches_and_validates_direct_api_response(monkeypatch):
    """Fetch one Etro gearset directly and validate the returned JSON."""
    gearset_id = "1dde8dd8-0953-4760-a5a4-1710a023f064"
    response_data = {
        "name": "Test build",
        "jobAbbrev": "PLD",
        "partyBonus": 1.05,
        "totalParams": [
            {"name": name, "value": value}
            for name, value in {
                "STR": 6772,
                "DET": 3066,
                "SKS": 420,
                "CRT": 3595,
                "DH": 1230,
                "Weapon Damage": 158,
                "TEN": 622,
            }.items()
        ],
    }
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(response_data).encode()
    request_arguments = {}

    def fake_get(url, **kwargs):
        request_arguments["url"] = url
        request_arguments.update(kwargs)
        return response

    monkeypatch.setattr("crit_app_v2.build_providers.etro.requests.get", fake_get)

    result = _list_gearset(gearset_id)

    assert result == EtroBuildResponse.model_validate(response_data)
    assert request_arguments["url"] == f"https://etro.gg/api/gearsets/{gearset_id}/"


def test_process_etro_id_rejects_malformed_uuid():
    """Reject malformed Etro gearset identifiers."""
    build_url = BuildUrl(build_url=AnyHttpUrl("https://etro.gg/gearset/3e100ab0-f774-4a21-8fd2-0958f05e28dbdd"))

    with pytest.raises(BuildProviderError) as error:
        _process_etro_id(build_url)

    assert error.value.category is BuildErrorCategory.REJECTED
    assert error.value.provider is BuildProvider.ETRO


def _response(job: str, party_bonus: float = 1.05, **stats) -> EtroBuildResponse:
    """Build a validated Etro response for a job from named stat values."""
    base = {"DET": 2000, "CRT": 2500, "DH": 1000, "Weapon Damage": 150}
    base.update(stats)
    return EtroBuildResponse.model_validate(
        {
            "name": "Build",
            "jobAbbrev": job,
            "partyBonus": party_bonus,
            "totalParams": [{"name": name, "value": value} for name, value in base.items()],
        }
    )


@pytest.mark.parametrize(
    ("main_stat", "party_bonus", "expected"),
    [(6000, 1.0, 6000), (6300, 1.05, 6000), (6772, 1.05, 6450), (214, 1.07, 200)],
    ids=["no-bonus", "exact-quotient", "rounded-stat", "float-precision"],
)
def test_etro_main_stat_removes_party_bonus(main_stat, party_bonus, expected):
    """Recover the unbonused main stat from Etro's rounded total."""
    stats = _process_etro_stats(_response("PLD", party_bonus, STR=main_stat, SKS=420, TEN=622))

    assert stats.main_stat == expected


def test_tank_stats_remove_party_bonus_and_keep_tenacity():
    """Divide the party bonus out of the main stat, using SKS and keeping Tenacity for Tanks."""
    stats = _process_etro_stats(_response("PLD", STR=6772, SKS=420, TEN=622))

    assert stats.main_stat == int(6772 / 1.05) + 1
    assert (stats.speed_stat, stats.tenacity, stats.determination) == (420, 622, 2000)


def test_healer_stats_use_spell_speed_and_have_no_tenacity():
    """Read MND and SPS for a Healer and omit Tenacity."""
    stats = _process_etro_stats(_response("WHM", MND=6000, SPS=500, TEN=999))

    assert stats.main_stat == int(6000 / 1.05) + 1
    assert (stats.speed_stat, stats.tenacity) == (500, None)


def test_load_etro_build_normalizes_the_api_response(monkeypatch):
    """Combine the URL, ID, name, role, and stats into one loaded build."""
    gearset_id = "1dde8dd8-0953-4760-a5a4-1710a023f064"
    monkeypatch.setattr(
        "crit_app_v2.build_providers.etro._list_gearset",
        lambda _id: _response("WHM", MND=6000, SPS=500),
    )
    build_url = BuildUrl(build_url=AnyHttpUrl(f"https://etro.gg/gearset/{gearset_id}"))

    loaded = load_etro_build(build_url)

    assert (str(loaded.build_id), loaded.build_name, loaded.build_role) == (gearset_id, "Build", Role.HEALER)
    assert loaded.build_stats.speed_stat == 500


@pytest.mark.parametrize(
    "url",
    [
        "https://xivgear.app/",
        "https://etro.gg/gearset/",
        "https://etro.gg/gearsets/1dde8dd8-0953-4760-a5a4-1710a023f064",
    ],
    ids=["other-provider", "no-id", "wrong-path"],
)
def test_process_etro_id_rejects_non_gearset_links(url):
    """Reject URLs that are not an Etro gearset link."""
    with pytest.raises(BuildProviderError) as error:
        _process_etro_id(BuildUrl(build_url=AnyHttpUrl(url)))

    assert error.value.category is BuildErrorCategory.REJECTED
