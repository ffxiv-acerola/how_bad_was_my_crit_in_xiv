"""Load independent provider builds for a trusted party roster."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from crit_app_v2.build_providers.build_dispatch import (
    load_job_build,
    validate_job_build_url,
)
from crit_app_v2.build_providers.errors import BuildProviderError
from crit_app_v2.build_providers.models import LoadedXivGearBuild, ValidatedRoleBuild
from crit_app_v2.fflogs_encounters.models import Encounter


class PartyBuildIssueKind(StrEnum):
    """Reasons one party build could not be applied."""

    PROVIDER = "provider"
    SET_REQUIRED = "set_required"
    ROLE_MISMATCH = "role_mismatch"
    INVALID_STATS = "invalid_stats"
    INVALID_ROW = "invalid_row"


@dataclass(frozen=True)
class PartyBuildSuccess:
    """A validated build and provider output for one player and input URL."""

    player_id: int
    url: str
    build: ValidatedRoleBuild
    loaded: dict[str, Any]
    selected_index: int | None


@dataclass(frozen=True)
class PartyBuildIssue:
    """One player's fetch failure without presentation-specific messages."""

    player_id: int | None
    player_name: str
    url: str
    kind: PartyBuildIssueKind
    provider_error: BuildProviderError | None = None


@dataclass(frozen=True)
class PartyBuildResults:
    """Successful builds and independent failures from a batch."""

    successes: tuple[PartyBuildSuccess, ...]
    issues: tuple[PartyBuildIssue, ...]


def fetch_party_builds(
    encounter: Encounter, rows: list[dict[str, Any]]
) -> PartyBuildResults:
    """Fetch nonempty links, continuing after errors for individual players.

    Browser rows supply only player IDs and URLs. Names and roles come from
    the trusted encounter. Duplicate and unknown IDs are rejected.
    """
    players = {player.player_id: player for player in encounter.players}
    counts: dict[int, int] = {}
    for row in rows:
        player_id = row.get("player_id")
        if type(player_id) is int:
            counts[player_id] = counts.get(player_id, 0) + 1

    successes: list[PartyBuildSuccess] = []
    issues: list[PartyBuildIssue] = []
    for row in rows:
        raw = row.get("gearset_url")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        raw_player_id = row.get("player_id")
        player_id: int | None = (
            raw_player_id
            if isinstance(raw_player_id, int) and not isinstance(raw_player_id, bool)
            else None
        )
        player = players.get(player_id) if player_id is not None else None
        url = raw.strip() if isinstance(raw, str) else ""
        if (
            player_id is None
            or player is None
            or counts.get(player_id) != 1
            or not isinstance(raw, str)
        ):
            issues.append(
                PartyBuildIssue(
                    player_id,
                    player.player_name if player else "Unknown player",
                    url,
                    PartyBuildIssueKind.INVALID_ROW,
                )
            )
            continue
        try:
            loaded = load_job_build(validate_job_build_url(url))
        except BuildProviderError as error:
            issues.append(
                PartyBuildIssue(
                    player_id,
                    player.player_name,
                    url,
                    PartyBuildIssueKind.PROVIDER,
                    error,
                )
            )
            continue
        if loaded.build_role is not player.role:
            issues.append(
                PartyBuildIssue(
                    player_id,
                    player.player_name,
                    url,
                    PartyBuildIssueKind.ROLE_MISMATCH,
                )
            )
            continue
        selected_index = None
        if isinstance(loaded, LoadedXivGearBuild):
            selected_index = loaded.build_index
            if selected_index is None:
                issues.append(
                    PartyBuildIssue(
                        player_id,
                        player.player_name,
                        url,
                        PartyBuildIssueKind.SET_REQUIRED,
                    )
                )
                continue
            selected = next(
                (
                    entry
                    for entry in loaded.sets
                    if entry.response_index == selected_index
                ),
                None,
            )
            if selected is None:
                issues.append(
                    PartyBuildIssue(
                        player_id,
                        player.player_name,
                        url,
                        PartyBuildIssueKind.SET_REQUIRED,
                    )
                )
                continue
            stats = selected.build_stats
        else:
            stats = loaded.build_stats
        try:
            build = ValidatedRoleBuild(role=player.role, stats=stats)
        except ValidationError:
            issues.append(
                PartyBuildIssue(
                    player_id,
                    player.player_name,
                    url,
                    PartyBuildIssueKind.INVALID_STATS,
                )
            )
            continue
        successes.append(
            PartyBuildSuccess(
                player_id, url, build, loaded.model_dump(mode="json"), selected_index
            )
        )
    return PartyBuildResults(tuple(successes), tuple(issues))
