"""Select a provider reference that still matches submitted build stats."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from crit_app_v2.build_providers.models import (
    BuildProvider,
    LoadedEtroBuild,
    LoadedXivGearBuild,
    ValidatedRoleBuild,
)


@dataclass(frozen=True)
class BuildReference:
    """Validated external provider URL and response-relative set selection."""

    provider: BuildProvider
    url: str
    build_id: str | None = None
    index: int | None = None


def submitted_build_reference(
    data: dict[str, Any] | None,
    selected_index: str | None,
    submitted: ValidatedRoleBuild,
) -> BuildReference | None:
    """Keep a loaded external reference only while its role and stats still match."""
    if not data:
        return None
    try:
        provider = data.get("build_provider")
        if provider == BuildProvider.ETRO:
            build = LoadedEtroBuild.model_validate(data)
            if build.build_url.build_provider is not BuildProvider.ETRO:
                return None
            if (
                urlsplit(str(build.build_url.build_url)).path.rstrip("/")
                != f"/gearset/{build.build_id}"
            ):
                return None
            if (
                build.build_role != submitted.role
                or build.build_stats != submitted.stats
            ):
                return None
            return BuildReference(
                BuildProvider.ETRO, str(build.build_url.build_url), str(build.build_id)
            )
        if provider == BuildProvider.XIV_GEAR:
            sheet = LoadedXivGearBuild.model_validate(data)
            if sheet.build_url.build_provider is not BuildProvider.XIV_GEAR:
                return None
            index = int(selected_index) if selected_index is not None else None
            matches = [entry for entry in sheet.sets if entry.response_index == index]
            if (
                len(matches) != 1
                or sheet.build_role != submitted.role
                or matches[0].build_stats != submitted.stats
            ):
                return None
            return BuildReference(
                BuildProvider.XIV_GEAR, str(sheet.build_url.build_url), index=index
            )
    except (ValidationError, TypeError, ValueError):
        return None
    return None
