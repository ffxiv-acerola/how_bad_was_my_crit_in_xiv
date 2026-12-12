"""Reconstruct saved links from original URLs or legacy build identifiers."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from crit_app_v2.build_providers.models import BuildProvider


def saved_build_url(
    build_id: str | None,
    provider: str | None,
    url: str | None = None,
    index: int | None = None,
) -> str:
    """Restore the original provider URL and any selected XIVGear sheet index."""
    if url:
        if provider != BuildProvider.XIV_GEAR or index is None:
            return url
        parts = urlsplit(url)
        query = parse_qsl(parts.query, keep_blank_values=True)
        if any(key == "onlySetIndex" for key, _ in query):
            return url
        query = [(key, value) for key, value in query if key != "selectedIndex"]
        query.append(("selectedIndex", str(index)))
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
        )
    if not build_id:
        return ""
    if provider == BuildProvider.ETRO:
        return f"https://etro.gg/gearset/{build_id}"
    if provider == BuildProvider.XIV_GEAR:
        page = build_id.replace("/", "|") if "bis" in build_id else f"sl|{build_id}"
        return f"https://xivgear.app/?page={page}"
    return ""
