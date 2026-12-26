"""Configure application logs for command-line and server processes."""

import logging
import os


def configure_logging() -> None:
    """Send application logs to stderr unless logging is already configured."""
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("crit_app").setLevel(level)
