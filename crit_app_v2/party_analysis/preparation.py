"""Prepare all party members before any analysis or prior-result lookup."""

from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from crit_app_v2.fflogs_encounters.models import Encounter
from crit_app_v2.game_data import Stats, required_stats
from crit_app_v2.game_data.encounters import get_encounter_spec
from crit_app_v2.party_analysis.models import PreparedPartyAnalysis
from crit_app_v2.player_analysis.preparation.player import (
    PreparationError,
    prepare_player_analysis,
)


class PartyPreparationErrorCode(StrEnum):
    """Categories of invalid party submissions."""

    ROSTER = "roster"
    STATS = "stats"
    PAYLOAD = "payload"
    PLAYER = "player"
    ENCOUNTER = "encounter"


class PartyPreparationError(ValueError):
    """A party submission could not be prepared for analysis."""

    def __init__(
        self, code: PartyPreparationErrorCode, player_id: int | None = None
    ) -> None:
        """Keep a safe error category and the affected player, if available."""
        super().__init__(code.value)
        self.code = code
        self.player_id = player_id


def prepare_party_analysis(
    encounter: Encounter,
    phase_id: str | int | None,
    stat_ids: object,
    values: object,
) -> PreparedPartyAnalysis:
    """Validate every submitted player build against a trusted encounter.

    Parameters
    ----------
    encounter
        Encounter loaded from server persistence.
    phase_id
        Submitted phase, or None for the complete fight.
    stat_ids, values
        Raw lists of Dash input identifiers and submitted stat values.

    Returns
    -------
    PreparedPartyAnalysis
        Complete party context with one validated input per player.

    Raises
    ------
    PartyPreparationError
        If the payload shape, roster, stat identifiers, encounter, phase, or
        any build is invalid.
    """
    if (
        not isinstance(stat_ids, list)
        or not isinstance(values, list)
        or any(not isinstance(item, dict) for item in stat_ids)
    ):
        raise PartyPreparationError(PartyPreparationErrorCode.PAYLOAD)
    if len(stat_ids) != len(values):
        raise PartyPreparationError(PartyPreparationErrorCode.STATS)
    players = {player.player_id: player for player in encounter.players}
    if not players or len(players) != len(encounter.players):
        raise PartyPreparationError(PartyPreparationErrorCode.ROSTER)
    submitted: dict[int, dict[Stats, Any]] = {}
    for identifier, value in zip(stat_ids, values, strict=True):
        try:
            player_id = identifier["player_id"]
            if (
                type(player_id) is not int
                or player_id not in players
                or identifier.get("type") != "party-stat"
            ):
                raise ValueError("Unknown player or field")
            stat = Stats(identifier["stat"])
        except (KeyError, TypeError, ValueError) as error:
            raise PartyPreparationError(PartyPreparationErrorCode.STATS) from error
        player_values = submitted.setdefault(player_id, {})
        if stat in player_values:
            raise PartyPreparationError(PartyPreparationErrorCode.STATS, player_id)
        player_values[stat] = value
    if set(submitted) != set(players):
        raise PartyPreparationError(PartyPreparationErrorCode.ROSTER)
    prepared_players = []
    for player in encounter.players:
        player_values = submitted[player.player_id]
        if set(player_values) != required_stats(player.role):
            raise PartyPreparationError(
                PartyPreparationErrorCode.STATS, player.player_id
            )
        try:
            prepared_players.append(
                prepare_player_analysis(
                    encounter, player.player_id, player.role, phase_id, player_values
                )
            )
        except PreparationError as error:
            raise PartyPreparationError(
                PartyPreparationErrorCode.PLAYER, player.player_id
            ) from error
    spec = get_encounter_spec(encounter.encounter_id)
    if spec is None:
        raise PartyPreparationError(PartyPreparationErrorCode.ENCOUNTER)
    try:
        return PreparedPartyAnalysis(
            encounter=encounter,
            phase_id=prepared_players[0].phase_id,
            encounter_level=spec.level,
            players=tuple(item.player_input for item in prepared_players),
        )
    except ValidationError as error:
        raise PartyPreparationError(PartyPreparationErrorCode.ENCOUNTER) from error
