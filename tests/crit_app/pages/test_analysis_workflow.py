"""Tests for the pre-rotation player-analysis callback flow."""

from types import SimpleNamespace
from unittest.mock import patch

import dash
import numpy as np
import pandas as pd
import pytest
from pydantic import AnyHttpUrl

from crit_app.analysis_history import history_from_storage
from crit_app.build_providers.models import RoleBuildStatsModel, ValidatedRoleBuild
from crit_app.fflogs_encounters.models import (
    Encounter,
    EncounterPlayer,
    EncounterUrl,
)
from crit_app.game_data import Job, Role
from crit_app.player_analysis.persistence.load import (
    SavedEncounterSelection,
    SavedJobBuild,
    SavedPlayerAnalysisError,
)
from crit_app.ui.fflogs_encounter import encounter_to_store

with patch("dash.register_page"):
    from crit_app.pages.analysis import (
        analyze_and_register_rotation,
        layout,
        load_encounter_from_url,
        open_result_interpretation,
        update_analysis_share_link,
    )


def _encounter() -> Encounter:
    """Build a validated encounter fixture with one Tank player."""
    return Encounter(
        encounter_url=EncounterUrl(build_url=AnyHttpUrl("https://www.fflogs.com/reports/abcdefghijklmnop?fight=7")),
        fight_id_resolved=7,
        encounter_id=93,
        encounter_name="Black Cat",
        last_phase_index=0,
        kill_time=100,
        excluded_enemy_ids=[],
        players=[
            EncounterPlayer(
                player_name="Player",
                player_server="Test Server",
                player_id=12,
                pet_ids=[],
                job=Job.WARRIOR,
                role=Role.TANK,
            )
        ],
        limit_break=None,
    )


def _analyze(encounter: Encounter, *, url: str | None = None, loaded_build=None, selected_build_index=None):
    """Call the player-analysis callback with a valid Warrior build draft."""
    return analyze_and_register_rotation(
        1,
        Role.TANK.value,
        4000,
        1500,
        400,
        2000,
        1000,
        100,
        500,
        encounter_to_store(encounter),
        url or "https://www.fflogs.com/reports/abcdefghijklmnop?fight=7",
        "0",
        "12",
        loaded_build=loaded_build,
        selected_build_index=selected_build_index,
    )


def test_encounter_load_callback_persists_supported_server_response(
    monkeypatch,
) -> None:
    """Persist the fetched model before returning it to the browser store."""
    encounter = _encounter()
    saved: list[Encounter] = []
    monkeypatch.setattr("crit_app.pages.analysis.fetch_encounter", lambda _url: encounter)
    monkeypatch.setattr("crit_app.pages.analysis.save_encounter", saved.append)

    result = load_encounter_from_url(1, "https://fflogs.example", Role.TANK.value)

    assert saved == [encounter]
    assert result[0] == encounter_to_store(encounter)


@pytest.mark.parametrize("existing_id", [None, "prior-id"], ids=["new", "concurrent-prior"])
def test_analysis_callback_completes_rotation_and_persists_result(
    monkeypatch,
    existing_id,
) -> None:
    """Save a new result or redirect when a concurrent request saved it first."""
    encounter = _encounter()
    monkeypatch.setattr(
        "crit_app.fflogs_encounters.encounter_preparation.load_encounter", lambda _report, _fight: encounter
    )
    prior_searches: list[tuple] = []

    def search_prior(*args):
        prior_searches.append(args)
        return None, False

    monkeypatch.setattr("crit_app.pages.analysis.search_prior_player_analyses", search_prior)
    rotation = SimpleNamespace(
        rotation_df=pd.DataFrame({"action": ["test"]}),
        actions_df=pd.DataFrame({"amount": [150000, 50000]}),
        action_dps=pd.DataFrame({"ability_name": ["Test Action"], "amount": [1000.0]}),
        fight_dps_time=100.0,
        fight_name="Black Cat",
        fight_start_time=0,
    )
    monkeypatch.setattr(
        "crit_app.player_analysis.calculation.player_calculation.build_rotation_table", lambda _prepared: rotation
    )
    monkeypatch.setattr(
        "crit_app.player_analysis.calculation.player_calculation.rotation_analysis",
        lambda *_args, **_kwargs: SimpleNamespace(
            t=100.0,
            rotation_mean=100.0,
            rotation_variance=1.0,
            rotation_std=1.0,
            rotation_skewness=0.0,
            rotation_dps_distribution=np.array([0.0002, 0.0004, 0.0002]),
            rotation_dps_support=np.array([1000.0, 1500.0, 2000.0]),
            unique_actions_distribution={
                "Test Action": {
                    "support": np.array([1000.0, 1500.0, 2000.0]),
                    "dps_distribution": np.array([0.0002, 0.0004, 0.0002]),
                }
            },
        ),
    )
    saved_records = []
    monkeypatch.setattr("crit_app.player_analysis.persistence.save.save_player_analysis_blobs", lambda *args: None)

    def save_if_new(record, creation):
        saved_records.append(record)
        assert creation.analysis_id == record.analysis_id
        return existing_id or record.analysis_id

    monkeypatch.setattr("crit_app.player_analysis.persistence.save.save_player_analysis_if_new", save_if_new)
    monkeypatch.setattr("crit_app.player_analysis.persistence.save.uuid4", lambda: "new-id")

    loaded = {
        "build_provider": "xivgear.app",
        "build_url": {"build_url": "https://xivgear.app/?page=bis%7Ctest"},
        "build_index": None,
        "build_role": "Tank",
        "sets": [
            {
                "response_index": 2,
                "build_name": "Build",
                "build_stats": {
                    "main_stat": 4000,
                    "determination": 1500,
                    "speed_stat": 400,
                    "critical_hit": 2000,
                    "direct_hit": 1000,
                    "weapon_damage": 100,
                    "tenacity": 500,
                },
            }
        ],
    }
    result = _analyze(encounter, loaded_build=loaded, selected_build_index="2")

    if existing_id:
        assert result == ("/analysis/prior-id", "", dash.no_update)
    else:
        assert result[:2] == ("/analysis/new-id", "Analysis complete (33.3%).")
        history = history_from_storage(result[2])
        assert [(r.analysis_id, r.player_name, r.encounter_short_name) for r in history.records] == [
            ("new-id", "Player", "m1s")
        ]
        assert history.records[0].percentile == pytest.approx(1 / 3)
    assert len(prior_searches) == 1
    assert prior_searches[0][3:6] == ("Warrior", 12, 4000)
    assert prior_searches[0][6] == 500
    assert saved_records[0].analysis_id == "new-id"
    assert saved_records[0].medication_amount == -1
    assert (saved_records[0].job_build_provider, saved_records[0].job_build_url, saved_records[0].job_build_index) == (
        "xivgear.app",
        "https://xivgear.app/?page=bis%7Ctest",
        2,
    )


@pytest.mark.parametrize("needs_recalculation", [False, True], ids=["current", "flagged"])
def test_analysis_callback_redirects_to_existing_analysis(monkeypatch, needs_recalculation) -> None:
    """Redirect to an existing matching analysis even when it needs recomputation."""
    encounter = _encounter()
    monkeypatch.setattr(
        "crit_app.fflogs_encounters.encounter_preparation.load_encounter", lambda _report, _fight: encounter
    )
    monkeypatch.setattr(
        "crit_app.pages.analysis.search_prior_player_analyses",
        lambda *_args: ("prior-id", needs_recalculation),
    )

    assert _analyze(encounter) == ("/analysis/prior-id", "", dash.no_update)


def test_analysis_callback_rejects_stale_fflogs_url(monkeypatch) -> None:
    """Require a URL resubmit when the input no longer matches the loaded fight."""
    encounter = _encounter()
    monkeypatch.setattr(
        "crit_app.fflogs_encounters.encounter_preparation.load_encounter",
        lambda *_args: pytest.fail("stale URL should be rejected before database access"),
    )

    result = _analyze(
        encounter,
        url="https://www.fflogs.com/reports/abcdefghijklmnop?fight=8",
    )

    assert result == (
        dash.no_update,
        "Please resubmit the FFLogs URL; the encounter changed.",
        dash.no_update,
    )


def _find_component(component, component_id):
    """Find a component by ID in a Dash component tree."""
    if isinstance(component, (list, tuple)):
        return next((found for child in component if (found := _find_component(child, component_id)) is not None), None)
    if getattr(component, "id", None) == component_id:
        return component
    children = getattr(component, "children", None)
    return _find_component(children, component_id) if children is not None else None


def _saved_analysis(results_data):
    """Build a saved analysis with valid result distributions."""
    encounter = _encounter().model_copy(update={"encounter_id": 1079, "last_phase_index": 3})
    role_build = ValidatedRoleBuild(
        role=Role.TANK,
        stats=RoleBuildStatsModel(
            main_stat=4000,
            tenacity=500,
            determination=1500,
            speed_stat=400,
            critical_hit=2000,
            direct_hit=1000,
            weapon_damage=100,
        ),
    )
    rotation, distribution = results_data
    return SimpleNamespace(
        job_build=SavedJobBuild(
            role_build=role_build,
            job_build_url="https://etro.gg/gearset/some-id",
        ),
        encounter_selection=SavedEncounterSelection(
            encounter=encounter,
            player=encounter.players[0],
            phase_id=2,
        ),
        rotation=rotation,
        distribution=distribution,
    )


def test_blank_page_enables_default_gearset() -> None:
    """Allow the default gearset to populate a new player analysis."""
    assert _find_component(layout(), "gearset-apply-default").data is True


@pytest.fixture
def saved_record(monkeypatch):
    """Supply an unflagged report for saved-page rendering tests."""
    record = SimpleNamespace(redo_rotation_flag=0, redo_dps_pdf_flag=0)
    monkeypatch.setattr("crit_app.pages.analysis.load_player_analysis_record", lambda _: record)


@pytest.mark.parametrize("rotation, distribution", [(1, 0), (0, 1), (1, 1)], ids=["rotation", "distribution", "both"])
def test_saved_page_shows_status_before_recompute(monkeypatch, rotation, distribution) -> None:
    """Render feedback before either flagged result is rebuilt."""
    record = SimpleNamespace(redo_rotation_flag=rotation, redo_dps_pdf_flag=distribution)
    monkeypatch.setattr("crit_app.pages.analysis.load_player_analysis_record", lambda _: record)
    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", lambda _: pytest.fail("Rerun blocked layout"))
    page = layout("saved-id")
    assert "Running your analysis again" in str(page.to_plotly_json())


def test_saved_page_restores_form_and_records_access(monkeypatch, saved_record, results_data) -> None:
    """Hydrate saved inputs and disable the default gearset on the saved page."""
    saved = _saved_analysis(results_data)
    encounter = saved.encounter_selection.encounter
    accesses = []
    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", lambda _: saved)
    monkeypatch.setattr("crit_app.pages.analysis.update_access_table", accesses.append)
    page = layout("saved-id")
    assert _find_component(page, "main-stat-input").value == 4000
    assert _find_component(page, "tenacity-stat-input").value == 500
    assert _find_component(page, "gearset-url").value == "https://etro.gg/gearset/some-id"
    assert _find_component(page, "gearset-apply-default").data is False
    assert _find_component(page, "loaded-encounter").data == encounter_to_store(encounter)
    assert _find_component(page, "phase-select").value == "2"
    assert {option["value"] for option in _find_component(page, "phase-select").data} == {"0", "1", "2", "3"}
    assert _find_component(page, "player-select").value == "12"
    assert accesses[0].analysis_id == "saved-id"


def test_saved_page_renders_rotation_and_action_results(monkeypatch, saved_record, results_data) -> None:
    """Render both tabs from the saved model using the same filtered DPS."""
    saved = _saved_analysis(results_data)
    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", lambda _: saved)
    monkeypatch.setattr("crit_app.pages.analysis.update_access_table", lambda _: None)

    page = layout("saved-id")

    rotation_graph = _find_component(page, "rotation-dps-graph")
    action_graph = _find_component(page, "action-dps-graph")
    assert rotation_graph.figure.data[1].x[0] == 30.0
    assert list(action_graph.figure.data[1].x) == [10.0, 20.0]
    assert _find_component(page, "player-results-tabs").value == "rotation"
    assert "100.0%" in str(page.to_plotly_json())
    assert _find_component(page, "raw-dps-notice") is not None
    modal = _find_component(page, {"type": "result-interpretation-modal", "analysis_id": "saved-id"})
    assert modal.closeButtonProps["children"].children == "Close result explanation"
    assert _find_component(page, {"type": "analysis-copy", "analysis_id": "saved-id"}) is not None
    assert _find_component(page, "xivanalysis-link").href == ("https://xivanalysis.com/fflogs/abcdefghijklmnop/7/12")


def test_saved_page_keeps_rotation_when_action_results_fail(monkeypatch, saved_record, results_data, caplog) -> None:
    """Log an action failure and display a safe alert without hiding rotation."""
    saved = _saved_analysis(results_data)
    saved.rotation.action_dps = saved.rotation.action_dps.iloc[:1]
    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", lambda _: saved)
    monkeypatch.setattr("crit_app.pages.analysis.update_access_table", lambda _: None)

    page = layout("saved-id")

    assert _find_component(page, "rotation-dps-graph") is not None
    alert = _find_component(page, "action-results-error")
    assert alert is not None
    assert "Action B" not in str(alert.children)
    assert "Unable to match observed action" in caplog.text


def test_saved_page_keeps_actions_when_rotation_results_fail(monkeypatch, saved_record, results_data, caplog) -> None:
    """Log a rotation failure and keep the independent action tab available."""
    saved = _saved_analysis(results_data)
    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", lambda _: saved)
    monkeypatch.setattr("crit_app.pages.analysis.update_access_table", lambda _: None)

    def fail(*_args):
        raise ValueError("private rotation detail")

    monkeypatch.setattr("crit_app.ui.player_results.make_rotation_pdf_figure", fail)
    page = layout("saved-id")

    assert _find_component(page, "action-dps-graph") is not None
    alert = _find_component(page, "rotation-results-error")
    assert alert is not None
    assert "private rotation detail" not in str(alert.children)
    assert "private rotation detail" in caplog.text


def test_saved_page_handles_unavailable_percentile(monkeypatch, saved_record, results_data, caplog) -> None:
    """Keep the saved page usable when its observed rotation percentile fails."""
    saved = _saved_analysis(results_data)
    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", lambda _: saved)
    monkeypatch.setattr("crit_app.pages.analysis.update_access_table", lambda _: None)

    def fail(*_args):
        raise ValueError("private percentile detail")

    monkeypatch.setattr("crit_app.ui.player_results.observed_rotation_result", fail)
    page = layout("saved-id")

    assert _find_component(page, "action-dps-graph") is not None
    assert _find_component(page, "rotation-results-error") is not None
    assert "Unable to display the result percentile" in str(page.to_plotly_json())
    assert "private percentile detail" in caplog.text


def test_saved_page_distinguishes_unknown_and_failed_analyses(monkeypatch, caplog) -> None:
    """Render not-found and load-error states without attempting access logging."""
    monkeypatch.setattr("crit_app.pages.analysis.load_player_analysis_record", lambda _: None)
    assert "404 Not Found" in str(layout("missing").to_plotly_json())

    monkeypatch.setattr(
        "crit_app.pages.analysis.load_player_analysis_record",
        lambda _: SimpleNamespace(redo_rotation_flag=0, redo_dps_pdf_flag=0),
    )

    def fail(_):
        raise OSError("missing blob")

    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", fail)
    assert "missing blob" not in str(layout("broken").to_plotly_json())
    assert "missing blob" in caplog.text
    assert "broken" in caplog.text


@pytest.mark.parametrize("logged", [True, False], ids=["logged", "logging-failed"])
def test_saved_page_reports_analysis_failure_accurately(monkeypatch, saved_record, logged) -> None:
    """Only claim the analysis failure was recorded when logging succeeded."""

    def fail(_):
        raise SavedPlayerAnalysisError(logged=logged) from RuntimeError("private detail")

    monkeypatch.setattr("crit_app.pages.analysis.load_player_results", fail)
    alert = layout("broken").children
    expected = (
        "There was an issue performing the analysis. This issue has been logged and will be addressed."
        if logged
        else "There was an issue performing the analysis. We couldn't log the issue; please try again later."
    )
    assert alert.children == expected


def test_result_interpretation_opens_on_click() -> None:
    """Open the result interpretation modal only after a click."""
    assert open_result_interpretation(1) is True
    with pytest.raises(dash.exceptions.PreventUpdate):
        open_result_interpretation(0)


@pytest.mark.parametrize("path", ["analysis", "party_analysis"], ids=["player", "party"])
def test_share_link_uses_current_origin_and_drops_query_and_fragment(path) -> None:
    """Copy the saved analysis URL on the current deployment, including its prefix."""
    result = update_analysis_share_link(
        f"https://example.test/prefix/{path}/saved-id?foo=1#section",
        {"type": "analysis-copy", "analysis_id": "saved-id"},
    )
    assert result == (
        f"https://example.test/prefix/{path}/saved-id",
        False,
    )


@pytest.mark.parametrize(
    "href",
    [None, "https://example.test/analysis/other", "javascript:alert(1)"],
    ids=["missing", "different-analysis", "unsupported-scheme"],
)
def test_share_link_is_disabled_for_invalid_location(href) -> None:
    """Avoid copying a missing, mismatched, or unsupported location."""
    assert update_analysis_share_link(href, {"type": "analysis-copy", "analysis_id": "saved-id"}) == (
        "",
        True,
    )
