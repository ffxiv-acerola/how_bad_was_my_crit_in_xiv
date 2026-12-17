"""Tests for Limit Break hit normalization and selection."""

import pytest

from crit_app_v2.fflogs_encounters import limit_break
from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory
from crit_app_v2.fflogs_encounters.models import Encounter


@pytest.fixture
def lb_encounter():
    """Provide a trusted fight with one excluded enemy and an LB actor."""
    return Encounter.model_validate(
        {
            "encounter_url": {"build_url": "https://www.fflogs.com/reports/abcdefghijklmnop?fight=7"},
            "fight_id_resolved": 7,
            "encounter_id": 1079,
            "encounter_name": "Futures Rewritten",
            "last_phase_index": 2,
            "kill_time": 90.0,
            "excluded_enemy_ids": [42],
            "players": [],
            "limit_break": {"player_id": 9},
        }
    )


def hit(timestamp, amount, target=11, **extra):
    """Build a landed LB event, optionally with provider annotations."""
    return {
        "type": "damage",
        "timestamp": timestamp,
        "targetID": target,
        "amount": amount,
        **extra,
    }


def page(data, cursor=None):
    """Wrap events with report-relative bounds and an optional next page."""
    return {
        "startTime": 1_700_000_000_000,
        "fights": [
            {
                "startTime": 10_000,
                "endTime": 100_000,
                "phaseTransitions": [
                    {"id": 1, "startTime": 10_000},
                    {"id": 2, "startTime": 50_000},
                ],
            }
        ],
        "events": {"data": data, "nextPageTimestamp": cursor},
    }


@pytest.mark.parametrize(
    ("phase_id", "expected"),
    [(0, [20, 30, 40, 50]), (1, [20]), (2, [30, 40, 50])],
    ids=["whole-fight", "before-transition", "final-phase"],
)
def test_load_filters_landed_damage_by_target_and_impact_window(monkeypatch, lb_encounter, phase_id, expected):
    """Count effective damage by impact, including separate hits of one cast."""
    events = [
        {**hit(48_000, 999), "type": "calculateddamage"},
        hit(49_999.5, 20, overkill=13, packetID=8),
        hit(50_000, 30, target=12, packetID=8),
        hit(50_000, 900, target=42, packetID=8),
        hit(75_000, 40),
        hit(100_000, 50),
        hit(100_001, 800),
    ]
    monkeypatch.setattr(limit_break, "query_report", lambda *_args, **_kw: page(events))
    hits = limit_break.load_limit_break_hits(lb_encounter, phase_id)
    assert [item.damage for item in hits] == expected
    if phase_id == 0:
        assert hits[0].timestamp_ms == 1_700_000_049_999.5
        assert limit_break.total_limit_break_damage(hits) == 140
        assert limit_break.total_limit_break_damage(hits, cutoff_timestamp_ms=1_700_000_050_000) == 50


def test_no_lb_actor_skips_query(lb_encounter, monkeypatch):
    """An encounter without an LB actor has zero hits without an API call."""
    monkeypatch.setattr(limit_break, "query_report", lambda *_args, **_kw: pytest.fail("Unexpected query"))
    encounter = lb_encounter.model_copy(update={"limit_break": None})
    assert limit_break.load_limit_break_hits(encounter, 0) == ()


def test_pagination_reuses_trusted_actor_and_fight(lb_encounter, monkeypatch):
    """Continue from the returned cursor and retain hits from every page."""
    pages = iter([page([hit(20_000, 5)], 50_000), page([hit(50_000, 6)])])
    requests = []

    def query(_query, variables, operation_name):
        requests.append(variables)
        return next(pages)

    monkeypatch.setattr(limit_break, "query_report", query)
    assert limit_break.total_limit_break_damage(limit_break.load_limit_break_hits(lb_encounter, 0)) == 11
    assert [request["startTime"] for request in requests] == [None, 50_000]
    assert all(
        request["id"] == [7] and request["limitBreakID"] == 9 and request["code"] == "abcdefghijklmnop"
        for request in requests
    )


@pytest.mark.parametrize(
    ("phase_id", "response"),
    [
        (3, page([])),
        (0, page([hit(20_000, -5)])),
        (0, page([], 50_000)),
    ],
    ids=["missing-phase", "invalid-landed-hit", "stalled-cursor"],
)
def test_invalid_response_is_not_treated_as_zero_damage(lb_encounter, monkeypatch, phase_id, response):
    """Surface malformed timing, event data, and stalled pagination."""
    monkeypatch.setattr(limit_break, "query_report", lambda *_args, **_kw: response)
    with pytest.raises(FFLogsError) as error:
        limit_break.load_limit_break_hits(lb_encounter, phase_id)
    assert error.value.category is FFLogsErrorCategory.UNEXPECTED_RESPONSE
