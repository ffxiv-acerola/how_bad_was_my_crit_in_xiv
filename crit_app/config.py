"""Load runtime settings for the v2 application."""

import os
from pathlib import Path

from dotenv import load_dotenv

_ = load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


def _required_setting(name: str) -> str:
    """Return a required environment setting or raise an actionable error."""
    value = os.environ.get(name)
    if value is None or not value.strip():
        raise ValueError(f"Missing required setting: {name}")
    return value


FFLOGS_TOKEN = _required_setting("FFLOGS_TOKEN")
DB_URI = Path(_required_setting("DB_URI")).resolve()
BLOB_URI = Path(_required_setting("BLOB_URI")).resolve()
DASH_CACHE_DIR = (
    Path(_required_setting("DASH_CACHE_DIR")).resolve()
    if "DASH_CACHE_DIR" in os.environ
    else DB_URI.parent / "dash-cache"
)
DEBUG = _required_setting("DASH_DEBUG").lower() == "true"
REACT_VERSION = (
    _required_setting("REACT_VERSION") if "REACT_VERSION" in os.environ else "19.2.4"
)
