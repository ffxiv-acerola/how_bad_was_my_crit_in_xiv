#!/bin/sh
set -e

/app/.venv/bin/python -m crit_app.db.setup "${SETUP_MODE:-create}"

exec "$@"
