"""Page titles and social-preview metadata for the v2 application."""

from html import escape
from urllib.parse import quote, unquote

from crit_app_v2.db.player_analysis import player_analysis_meta_info
from crit_app_v2.game_data import JOB_SPECS, Job
from crit_app_v2.ui.fflogs_encounter import format_kill_time

_SITE_URL = "https://www.howbadwasmycritinxiv.com"
_SITE_TITLE = "How bad was my crit in FFXIV?"
_DEFAULT_DESCRIPTION = "Analyze crit RNG for FFXIV!"
_PREVIEW_IMAGE_URL = f"{_SITE_URL}/assets/meta_image.png"
_PREVIEW_IMAGE_ALT = "How bad was my crit in FFXIV"


def _saved_analysis_title(analysis_id: str | None) -> str | None:
    """Return a saved analysis title when metadata exists."""
    if analysis_id is None:
        return None
    meta_info = player_analysis_meta_info(analysis_id)
    if meta_info is None:
        return None

    player_name, job, encounter_name, kill_time = meta_info
    job_abbreviation = JOB_SPECS[Job(job)].etro_name.upper()
    return (
        f"Analysis: {player_name} ({job_abbreviation}); {encounter_name} "
        f"({format_kill_time(kill_time)})"
    )


def analysis_page_title(analysis_id: str | None = None) -> str:
    """Return the document title for a saved or new analysis page."""
    return _saved_analysis_title(analysis_id) or "Player analysis"


def analysis_page_description(analysis_id: str | None = None) -> str:
    """Return a share description for a saved or new analysis page."""
    return _saved_analysis_title(analysis_id) or _DEFAULT_DESCRIPTION


def analysis_page_image_url() -> str:
    """Return the absolute URL of the v2-hosted social preview image."""
    return _PREVIEW_IMAGE_URL


def application_meta_tags() -> list[dict[str, str]]:
    """Return site-wide image and browser metadata for Dash's HTML head.

    Returns
    -------
    list[dict[str, str]]
        Static metadata shared by all pages; Dash adds page title, description,
        image, and Twitter/Open Graph basics from each page registration.
    """
    return [
        {"name": "theme-color", "content": "#1a1b1e"},
        {"property": "og:site_name", "content": _SITE_TITLE},
        {"property": "og:image:secure_url", "content": _PREVIEW_IMAGE_URL},
        {"property": "og:image:type", "content": "image/png"},
        {"property": "og:image:width", "content": "1200"},
        {"property": "og:image:height", "content": "630"},
        {"property": "og:image:alt", "content": _PREVIEW_IMAGE_ALT},
        {"name": "twitter:image:alt", "content": _PREVIEW_IMAGE_ALT},
    ]


def analysis_page_canonical_url(path: str) -> str | None:
    """Return a canonical absolute URL for an analysis route."""
    if path == "/analysis":
        return f"{_SITE_URL}/analysis"
    prefix = "/analysis/"
    if path.startswith(prefix):
        analysis_id = unquote(path.removeprefix(prefix))
        return f"{_SITE_URL}{prefix}{quote(analysis_id, safe='')}"
    return None


def add_canonical_url_meta_tag(document: str, canonical_url: str) -> str:
    """Insert a canonical Open Graph URL into a rendered HTML document."""
    head_end = document.find("</head>")
    if head_end == -1:
        raise ValueError("Rendered HTML document is missing its closing head tag")
    meta_tag = f'<meta property="og:url" content="{escape(canonical_url, quote=True)}">'
    return document[:head_end] + meta_tag + document[head_end:]
