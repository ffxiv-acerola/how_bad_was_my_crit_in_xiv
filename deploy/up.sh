#!/bin/sh
set -eu

# Resolve the project version from the repository, regardless of the caller's cwd.
cd "$(dirname "$0")/.."
APP_VERSION=$(uv version --short)
export APP_VERSION

echo "Building and starting crit-app:${APP_VERSION}"
exec docker compose up --build -d --remove-orphans
