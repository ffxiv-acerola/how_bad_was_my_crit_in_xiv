#!/bin/sh
set -e

/app/.venv/bin/python -m crit_app.db.setup

exec "$@"
