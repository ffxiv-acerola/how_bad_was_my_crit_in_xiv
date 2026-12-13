"""Resolve submitted encounter references to trusted server encounter data."""

import logging
from typing import Any

from pydantic import AnyHttpUrl, BaseModel, ValidationError

from crit_app_v2.db.encounter import load_encounter
from crit_app_v2.fflogs_encounters.models import Encounter, EncounterUrl

logger = logging.getLogger(__name__)


class LoadedEncounterReference(BaseModel):
    """Browser identifiers for the encounter previously loaded into the form."""

    encounter_url: EncounterUrl
    fight_id_resolved: int


class EncounterPreparationError(ValueError):
    """A stale browser reference or unavailable server encounter."""

    def __init__(self, *, unavailable: bool) -> None:
        """Record whether the server encounter was unavailable."""
        super().__init__(
            "Encounter unavailable" if unavailable else "Encounter changed"
        )
        self.unavailable = unavailable


def prepare_encounter(raw_url: str, loaded_data: dict[str, Any]) -> Encounter:
    """Validate submitted identifiers and load the trusted encounter.

    Parameters
    ----------
    raw_url
        Current FFLogs URL submitted from the form.
    loaded_data
        Browser store containing the previously loaded encounter identifiers.

    Returns
    -------
    Encounter
        Encounter loaded from server persistence.

    Raises
    ------
    EncounterPreparationError
        If the browser reference is stale or the server record is unavailable.
    """
    try:
        reference = LoadedEncounterReference.model_validate(loaded_data)
        url = EncounterUrl(build_url=AnyHttpUrl(raw_url.strip()))
    except (ValidationError, ValueError, TypeError) as error:
        raise EncounterPreparationError(unavailable=False) from error
    fight_id = reference.fight_id_resolved
    if (
        not isinstance(reference.encounter_url.fight_id, int)
        or reference.encounter_url.fight_id != fight_id
        or url.report_id != reference.encounter_url.report_id
        or url.fight_id != fight_id
    ):
        raise EncounterPreparationError(unavailable=False)
    try:
        encounter = load_encounter(reference.encounter_url.report_id, fight_id)
    except (ValidationError, ValueError) as error:
        logger.exception(
            "Unable to load stored encounter %s fight %s", url.report_id, fight_id
        )
        raise EncounterPreparationError(unavailable=True) from error
    if encounter is None:
        raise EncounterPreparationError(unavailable=True)
    return encounter
