"""Prepare player analysis inputs from a trusted encounter and submitted values."""

from enum import StrEnum
from typing import Mapping

from pydantic import ValidationError

from crit_app_v2.fflogs_encounters.models import Encounter, EncounterPlayer
from crit_app_v2.game_data import ROLE_SPECS, Role, Stats
from crit_app_v2.game_data.encounters import get_encounter_spec
from crit_app_v2.player_analysis.preparation.helpers import (
    compute_party_bonus,
    normalize_phase,
)
from crit_app_v2.player_analysis.preparation.models import (
    PlayerAnalysisInput,
    PlayerAnalysisStats,
    PreparedPlayerAnalysis,
)


class PreparationErrorCode(StrEnum):
    """Categories of invalid submitted player analysis inputs."""

    PLAYER = "player"
    PHASE = "phase"
    BUILD = "build"
    ENCOUNTER = "encounter"
    INCONSISTENT = "inconsistent"


class PreparationError(ValueError):
    """A preparation failure with a presentation-independent category."""

    def __init__(self, code: PreparationErrorCode) -> None:
        """Store the category for the caller to render."""
        super().__init__(code.value)
        self.code = code


def prepare_player_input(
    player: EncounterPlayer, values: Mapping[Stats, object], party_bonus: float
) -> PlayerAnalysisInput:
    """Validate submitted build stats for a trusted roster player."""
    stats = PlayerAnalysisStats.model_validate(
        {
            "job": player.job,
            "build": {
                "role": player.role,
                "stats": {
                    stat.value: (
                        values.get(stat)
                        if stat is not Stats.TENACITY
                        or ROLE_SPECS[player.role].requires_tenacity
                        else None
                    )
                    for stat in Stats
                },
            },
            "party_bonus": party_bonus,
        }
    )
    return PlayerAnalysisInput(player=player, stats=stats)


def prepare_player_analysis(
    encounter: Encounter,
    player_id: int,
    role: Role,
    phase_id: str | int | None,
    values: Mapping[Stats, int | None],
) -> PreparedPlayerAnalysis:
    """Validate submitted build and selection against a trusted encounter.

    Parameters
    ----------
    encounter
        Encounter loaded from server persistence.
    player_id, role, phase_id
        Submitted player, role, and phase selections. A missing phase selects
        the entire fight.
    values
        Submitted build statistics keyed by domain stat.

    Returns
    -------
    PreparedPlayerAnalysis
        Validated context ready for rotation analysis.

    Raises
    ------
    PreparationError
        If the selected player, encounter, phase, or build is invalid.
    """
    matches = [player for player in encounter.players if player.player_id == player_id]
    if len(matches) != 1 or matches[0].role is not role:
        raise PreparationError(PreparationErrorCode.PLAYER)
    player = matches[0]
    try:
        parsed_phase = normalize_phase(encounter, phase_id)
    except (TypeError, ValueError) as error:
        raise PreparationError(PreparationErrorCode.PHASE) from error
    try:
        player_input = prepare_player_input(
            player, values, compute_party_bonus(encounter)
        )
    except ValidationError as error:
        raise PreparationError(PreparationErrorCode.BUILD) from error
    spec = get_encounter_spec(encounter.encounter_id)
    if spec is None:
        raise PreparationError(PreparationErrorCode.ENCOUNTER)
    try:
        return PreparedPlayerAnalysis(
            encounter=encounter,
            player_input=player_input,
            phase_id=parsed_phase,
            encounter_level=spec.level,
        )
    except ValidationError as error:
        codes = {item["type"] for item in error.errors()}
        if "unavailable_phase" in codes or any(
            item["loc"] == ("phase_id",) for item in error.errors()
        ):
            code = PreparationErrorCode.PHASE
        elif "unsupported_encounter" in codes:
            code = PreparationErrorCode.ENCOUNTER
        else:
            code = PreparationErrorCode.INCONSISTENT
        raise PreparationError(code) from error
