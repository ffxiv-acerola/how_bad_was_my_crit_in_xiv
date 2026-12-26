"""Run an isolated v2 app with deterministic external-service responses."""

import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import requests
from werkzeug.serving import make_server

from crit_app.build_providers import xivgear
from crit_app.build_providers.models import XivGearResponse
from crit_app.db.setup import initialize_database
from crit_app.fflogs_encounters import encounters
from crit_app.party_analysis.calculation import party_calculation
from crit_app.player_analysis.calculation import player_calculation
from crit_app.player_analysis.persistence import load as player_load
from crit_app.player_analysis.preparation.models import PreparedPlayerAnalysis

REPORT_ID = "abcdefghijklmnop"
BUILD_URL = "https://xivgear.app/?page=bis|nin|current"


def _xivgear_response(raw_url):
    """Return a synthetic two-set sheet without contacting XIVGear."""
    if str(raw_url) == BUILD_URL + "&selectedIndex=0&slow=1":
        time.sleep(1.5)
    elif str(raw_url) not in (BUILD_URL, BUILD_URL + "&selectedIndex=0", BUILD_URL + "&selectedIndex=1"):
        raise ValueError(f"Unexpected XIVGear URL: {raw_url}")
    stats = {
        "job": "NIN",
        "dexterity": 6494,
        "determination": 2527,
        "skillspeed": 420,
        "crit": 3605,
        "dhit": 1961,
        "wdPhys": 158,
    }
    return XivGearResponse.model_validate(
        {
            "sets": [
                {"name": "First test set", "computedStats": stats},
                {
                    "name": "Second test set",
                    "computedStats": {**stats, "crit": 3606},
                },
            ]
        }
    )


def _fflogs_report(_query, variables, operation_name):
    """Return a synthetic FFLogs encounter in the API's report shape."""
    if operation_name != "EncounterInfo" or variables.get("code") != REPORT_ID or variables.get("id") not in (7, 8, 9):
        raise ValueError(f"Unexpected FFLogs request: {operation_name} {variables}")
    return {
        "fights": [
            {
                "name": "Black Cat",
                "encounterID": 93,
                "kill": True,
                "startTime": 1000,
                "endTime": 101000,
                "combatTime": 100000,
                "lastPhase": 0,
                "friendlyPets": None,
                "enemyNPCs": None,
            }
        ],
        "playerDetails": {
            "data": {
                "playerDetails": {
                    "dps": [
                        {
                            "name": "Browser Tester",
                            "id": 12,
                            "server": "Test Server",
                            "type": "Ninja",
                        },
                        {
                            "name": "Second Tester",
                            "id": 13,
                            "server": "Test Server",
                            "type": "Ninja",
                        },
                        *(
                            [
                                {"name": "Tank Tester", "id": 20, "server": "Test Server", "type": "Warrior"},
                                {"name": "Healer Tester", "id": 21, "server": "Test Server", "type": "WhiteMage"},
                                {"name": "Ranged Tester", "id": 22, "server": "Test Server", "type": "Bard"},
                                {"name": "Caster Tester", "id": 23, "server": "Test Server", "type": "BlackMage"},
                            ]
                            if variables["id"] == 8
                            else []
                        ),
                        *(
                            [
                                {"name": f"Player {index}", "id": index, "server": "Test Server", "type": "Ninja"}
                                for index in range(30, 36)
                            ]
                            if variables["id"] == 9
                            else []
                        ),
                    ]
                }
            }
        },
        "table": {"data": {"entries": []}},
    }


def _rotation(_prepared: PreparedPlayerAnalysis):
    """Return a picklable rotation for the real persistence and results pages."""
    return SimpleNamespace(
        rotation_df=pd.DataFrame({"action": ["Test Action"]}),
        actions_df=pd.DataFrame({"amount": [100000]}),
        action_dps=pd.DataFrame({"ability_name": ["Test Action"], "amount": [1000.0]}),
        fight_dps_time=100.0,
        fight_name="Black Cat",
        fight_start_time=0,
        fight_end_time=100_000,
        kill=False,
    )


def _distribution(_prepared, _rotation_df, analysis_time, **_kwargs):
    """Return a small valid distribution without querying FFLogs."""
    if analysis_time == 1:
        time.sleep(0.4)
        support = np.array([99980.0, 100000.0, 100020.0])
        density = np.array([0.025, 0.05, 0.025])
        mean, variance = 100000.0, 200.0
    else:
        support = np.array([1000.0, 1500.0, 2000.0])
        density = np.array([0.0002, 0.0004, 0.0002])
        mean, variance = 1500.0, 1.0
    return SimpleNamespace(
        t=analysis_time,
        rotation_mean=mean,
        rotation_variance=variance,
        rotation_std=np.sqrt(variance),
        rotation_skewness=0.0,
        rotation_dps_distribution=density,
        rotation_dps_support=support,
        unique_actions_distribution={"Test Action": {"support": support, "dps_distribution": density}},
    )


def _unexpected_request(*_args, **_kwargs):
    """Fail explicitly if a test accidentally tries to reach an external API."""
    raise RuntimeError("Unexpected outgoing HTTP request in browser test")


def main():
    """Initialize temporary storage and serve the test app on an ephemeral port."""
    logging.basicConfig(level=logging.INFO, force=True)
    initialize_database()
    with (
        patch.object(xivgear, "_query_xiv_gear_sets", new=_xivgear_response),
        patch.object(encounters, "query_report", new=_fflogs_report),
        patch.object(requests.sessions.Session, "request", new=_unexpected_request),
    ):
        from crit_app.app import app, server

        app.enable_dev_tools(debug=True, dev_tools_hot_reload=False)

        with (
            patch.object(player_calculation, "build_rotation_table", new=_rotation),
            patch.object(player_calculation, "rotation_analysis", new=_distribution),
            patch.object(party_calculation, "build_rotation_table", new=_rotation),
            patch.object(player_load, "build_rotation_table", new=_rotation),
        ):
            http_server = make_server("127.0.0.1", 0, server, threaded=True)
            Path(os.environ["BROWSER_TEST_PORT_FILE"]).write_text(str(http_server.server_port), encoding="utf-8")
            http_server.serve_forever()


if __name__ == "__main__":
    main()
