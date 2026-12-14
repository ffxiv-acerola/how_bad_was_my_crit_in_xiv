"""Tests for resolving browser encounter references against server data."""

import pytest

from crit_app_v2.fflogs_encounters import encounter_preparation as preparation
from crit_app_v2.game_data import Job, Role


def test_preparation_returns_trusted_server_encounter(make_prepared, monkeypatch):
    """Ignore browser roster changes and return the server encounter."""
    encounter = make_prepared(Role.TANK, Job.WARRIOR).encounter
    data = encounter.model_dump(mode="json")
    data["players"] = []
    monkeypatch.setattr(preparation, "load_encounter", lambda *_: encounter)
    assert preparation.prepare_encounter(str(encounter.encounter_url.build_url), data) is encounter


@pytest.mark.parametrize("case", ["bad-store", "changed-url", "last-fight", "missing", "invalid"], ids=str)
def test_preparation_rejects_stale_or_unavailable_encounter(make_prepared, monkeypatch, case):
    """Classify stale references separately from missing or invalid server records."""
    encounter = make_prepared(Role.TANK, Job.WARRIOR).encounter
    data = encounter.model_dump(mode="json")
    url = str(encounter.encounter_url.build_url)
    if case == "bad-store":
        data = {}
    elif case == "changed-url":
        url = url.replace("fight=2", "fight=3")
    elif case == "last-fight":
        data["encounter_url"]["build_url"] = url.replace("fight=2", "fight=last")

    def load(*_args):
        if case == "invalid":
            raise ValueError("invalid stored encounter")
        if case == "missing":
            return None
        pytest.fail("Stale browser data must not reach server lookup")

    monkeypatch.setattr(preparation, "load_encounter", load)
    with pytest.raises(preparation.EncounterPreparationError) as error:
        preparation.prepare_encounter(url, data)
    assert error.value.unavailable is (case in {"missing", "invalid"})
