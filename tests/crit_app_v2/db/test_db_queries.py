"""Tests for encounter, player-analysis and party-analysis queries against the production schema."""

import pytest
from pydantic import AnyHttpUrl

from crit_app_v2.db import connection, party_analysis, player_analysis
from crit_app_v2.db.encounter import (
    _id_list_from_db,
    get_party_analysis_calculation_info,
    get_player_analysis_job_records,
    load_encounter,
    save_encounter,
)
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer, EncounterUrl
from crit_app_v2.game_data import Job, Role

REPORT = "abcdefghijklmnop"
PLAYERS = [
    ("Tank", 1, Job.WARRIOR, Role.TANK),
    ("Healer", 2, Job.WHITE_MAGE, Role.HEALER),
    ("Melee", 3, Job.DRAGOON, Role.MELEE),
    ("Ranged", 4, Job.BARD, Role.PHYSICAL_RANGED),
]


def _encounter(*, pets: dict[int, list[int]] | None = None, excluded: list[int] | None = None) -> Encounter:
    """Build a four-player encounter, optionally with pets and excluded enemies."""
    pets = pets or {}
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl(f"https://www.fflogs.com/reports/{REPORT}?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=120.5,
        excluded_enemy_ids=excluded or [],
        players=[
            EncounterPlayer(
                player_name=name, player_server="S", player_id=pid, pet_ids=pets.get(pid, []), job=job, role=role
            )
            for name, pid, job, role in PLAYERS
        ],
        limit_break=None,
    )


def _record(analysis_id: str, name: str, job: Job, **overrides) -> player_analysis.PlayerAnalysisRecord:
    """Build a report record for one of the encounter's players."""
    values = dict(
        analysis_id=analysis_id,
        report_id=REPORT,
        fight_id=7,
        phase_id=0,
        encounter_name="Black Cat",
        active_dps_time=100.0,
        job=job.value,
        player_id=next(pid for player_name, pid, _, _ in PLAYERS if player_name == name),
        main_stat_pre_bonus=5000,
        main_stat=5050,
        main_stat_type="mind",
        secondary_stat_pre_bonus=None,
        secondary_stat=None,
        secondary_stat_type=None,
        determination=2000,
        speed=400,
        critical_hit=2500,
        direct_hit=1000,
        weapon_damage=145,
        delay=3.44,
        medication_amount=-1,
        party_bonus=1.05,
    )
    values.update(overrides)
    return player_analysis.PlayerAnalysisRecord(**values)


@pytest.fixture
def saved_party(app_database):
    """Persist an encounter, one report per player, and a party report linking them."""
    save_encounter(_encounter(pets={4: [104]}, excluded=[55]))
    for name, pid, job, _role in reversed(PLAYERS):
        player_analysis.update_report_table(_record(f"analysis-{pid}", name, job))
    party_analysis.update_party_report_table(
        ("party-1", REPORT, 7, 0, "analysis-1", "analysis-2", "analysis-3", "analysis-4", None, None, None, None, 1)
    )


@pytest.mark.parametrize(
    ("stored", "expected"),
    [(None, None), ("null", None), ("[]", None), ('"[]"', None), ("[1, 2]", (1, 2)), ('"[1, 2]"', (1, 2))],
    ids=["sql-null", "json-null", "empty", "legacy-empty", "ids", "legacy-double-encoded"],
)
def test_stored_id_lists_are_parsed(stored, expected):
    """Parse the JSON ID lists stored with an encounter."""
    assert _id_list_from_db(stored) == expected


@pytest.mark.parametrize(
    "stored",
    ["not json", '{"a": 1}', '[1, "2"]', "[true]", "[1.5]", '"not json"', '"[true]"'],
    ids=[
        "invalid-json",
        "object",
        "string-item",
        "boolean-item",
        "float-item",
        "invalid-inner-json",
        "invalid-inner-list",
    ],
)
def test_malformed_stored_id_lists_are_rejected(stored):
    """Refuse stored ID lists that are not JSON lists of integers."""
    with pytest.raises(ValueError):
        _id_list_from_db(stored)


def test_load_encounter_rejects_rows_that_disagree_about_the_fight(app_database):
    """Detect corrupted storage where players of one fight carry different fight metadata."""
    save_encounter(_encounter())
    with connection.get_connection() as db:
        db.execute("UPDATE encounter SET encounter_name = 'Other' WHERE player_id = 1")

    with pytest.raises(ValueError, match="disagree"):
        load_encounter(REPORT, 7)


def test_load_encounter_compares_decoded_legacy_exclusions(app_database):
    """Treat single- and double-encoded legacy exclusion lists as the same metadata."""
    save_encounter(_encounter(excluded=[55]))
    with connection.get_connection() as db:
        db.execute("""UPDATE encounter SET excluded_enemy_ids = '"[55]"' WHERE player_id = 1""")

    loaded = load_encounter(REPORT, 7)

    assert loaded is not None
    assert loaded.excluded_enemy_ids == (55,)


def test_empty_legacy_ids_and_null_round_trip_as_none(app_database):
    """Load empty legacy ID arrays and NULL consistently across roster rows."""
    save_encounter(_encounter())
    with connection.get_connection() as db:
        assert all(
            pet_ids is None and excluded_ids is None
            for pet_ids, excluded_ids in db.execute("SELECT pet_ids, excluded_enemy_ids FROM encounter")
        )
        db.execute("UPDATE encounter SET pet_ids = '[]', excluded_enemy_ids = '[]'")
        db.execute("UPDATE encounter SET excluded_enemy_ids = NULL WHERE player_id = 1")

    loaded = load_encounter(REPORT, 7)
    assert loaded is not None
    assert loaded.excluded_enemy_ids is None
    assert all(player.pet_ids is None for player in loaded.players)

    save_encounter(loaded)
    assert load_encounter(REPORT, 7) == loaded


def test_load_encounter_rejects_different_decoded_exclusions(app_database):
    """Reject genuinely different exclusion lists even when one is double encoded."""
    save_encounter(_encounter(excluded=[55]))
    with connection.get_connection() as db:
        db.execute("""UPDATE encounter SET excluded_enemy_ids = '"[56]"' WHERE player_id = 1""")

    with pytest.raises(ValueError, match="disagree"):
        load_encounter(REPORT, 7)


def test_load_encounter_returns_none_for_an_unknown_fight(app_database):
    """Report a missing fight as ``None``."""
    assert load_encounter(REPORT, 99) is None


def test_player_job_records_exclude_limit_break(saved_party):
    """List playable players only, ordered by player ID."""
    with connection.get_connection() as db:
        db.execute(
            "INSERT INTO encounter SELECT report_id, fight_id, encounter_id, last_phase_index, encounter_name, "
            "kill_time, 'Limit Break', NULL, 99, NULL, excluded_enemy_ids, 'LimitBreak', 'Limit Break' "
            "FROM encounter WHERE player_id = 1"
        )

    records = get_player_analysis_job_records(REPORT, 7)

    assert [record["player_id"] for record in records] == [1, 2, 3, 4]
    assert records[0] == {"player_name": "Tank", "player_id": 1, "job": "Warrior", "role": "Tank"}


def test_party_calculation_info_maps_players_to_pets_and_finds_limit_break(saved_party):
    """Return the encounter ID, Limit Break actor and per-player pet IDs."""
    with connection.get_connection() as db:
        db.execute(
            "INSERT INTO encounter SELECT report_id, fight_id, encounter_id, last_phase_index, encounter_name, "
            "kill_time, 'Limit Break', NULL, 99, NULL, excluded_enemy_ids, 'LimitBreak', 'Limit Break' "
            "FROM encounter WHERE player_id = 1"
        )

    encounter_id, limit_break_id, pets = get_party_analysis_calculation_info(REPORT, 7)

    assert (encounter_id, limit_break_id) == (93, 99)
    assert pets[4] == [104] and pets[1] is None


def test_party_calculation_info_for_an_unknown_fight(app_database):
    """Return empty values when the fight is not stored."""
    assert get_party_analysis_calculation_info(REPORT, 99) == (None, None, None)


def test_player_analysis_meta_info(saved_party):
    """Return player, job, encounter name and kill time for a stored analysis."""
    assert player_analysis.player_analysis_meta_info("analysis-1") == ("Tank", "Warrior", "Black Cat", 120.5)
    assert player_analysis.player_analysis_meta_info("missing") is None


def test_player_analysis_id_validity(saved_party):
    """Only stored, non-null IDs are valid."""
    assert player_analysis.check_valid_player_analysis_id("analysis-1") is True
    assert player_analysis.check_valid_player_analysis_id("missing") is False
    assert player_analysis.check_valid_player_analysis_id(None) is False


def test_duplicate_prior_analyses_reuse_a_deterministic_record(app_database, caplog):
    """Reuse an existing analysis without breaking links to duplicate rows."""
    for analysis_id in ("second", "first"):
        record = _record(analysis_id, "Healer", Job.WHITE_MAGE)
        player_analysis.update_report_table(
            record.model_copy(update={"redo_rotation_flag": int(analysis_id == "first")})
        )

    result = player_analysis.search_prior_player_analyses(
        REPORT, 7, 0, "WhiteMage", 2, 5000, None, 2000, 400, 2500, 1000, 145, 3.44, 1.05
    )
    assert result == ("first", True)
    assert player_analysis.check_valid_player_analysis_id("second")
    assert "duplicate" in caplog.text.lower()


def test_non_tank_search_ignores_the_secondary_stat(app_database):
    """Match a non-tank on its main stats even if the stored secondary stat differs."""
    player_analysis.update_report_table(_record("healer", "Healer", Job.WHITE_MAGE, secondary_stat_pre_bonus=214))

    result = player_analysis.search_prior_player_analyses(
        REPORT, 7, 0, "WhiteMage", 2, 5000, 999, 2000, 400, 2500, 1000, 145, 3.44, 1.05
    )

    assert result == ("healer", False)


def test_analysis_information_joins_report_and_encounter_and_decodes_id_lists(saved_party):
    """Return the report joined to its encounter row, with ID lists decoded."""
    info = player_analysis.retrieve_player_analysis_information("analysis-4")

    assert info is not None
    assert (info["player_id"], info["role"], info["encounter_id"], info["kill_time"]) == (
        4,
        Role.PHYSICAL_RANGED.value,
        93,
        120.5,
    )
    assert info["pet_ids"] == [104]
    assert info["excluded_enemy_ids"] == [55]
    assert (info["redo_rotation_flag"], info["redo_dps_pdf_flag"]) == (0, 0)


def test_party_encounter_info(saved_party):
    """Return the fight and recompute flag for a party analysis."""
    assert party_analysis.get_party_analysis_encounter_info("party-1") == (REPORT, 7, 0, 0, 93, "Black Cat", 120.5, 1)


def test_party_player_builds_are_ordered_and_offer_selector_options(saved_party):
    """Return each party member's build, ordered by job then name, with selector options."""
    builds, options = party_analysis.get_party_analysis_player_build("party-1")

    assert [build["job"] for build in builds] == ["Bard", "Dragoon", "Warrior", "WhiteMage"]
    assert options == [
        ["Bard", "Ranged", "analysis-4"],
        ["Dragoon", "Melee", "analysis-3"],
        ["Warrior", "Tank", "analysis-1"],
        ["WhiteMage", "Healer", "analysis-2"],
    ]
    assert builds[0]["player_id"] == 4 and builds[0]["analysis_id"] == "analysis-4"
