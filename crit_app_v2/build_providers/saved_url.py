"""Reconstruct links from legacy report-table build identifiers."""

from crit_app_v2.build_providers.models import BuildProvider


def saved_build_url(build_id: str | None, provider: str | None) -> str:
    """Reconstruct a saved Etro or XIVGear URL, preserving legacy set indices."""
    if not build_id:
        return ""
    if provider == BuildProvider.ETRO:
        return f"https://etro.gg/gearset/{build_id}"
    if provider == BuildProvider.XIV_GEAR:
        page = build_id.replace("/", "|") if "bis" in build_id else f"sl|{build_id}"
        return f"https://xivgear.app/?page={page}"
    return ""
