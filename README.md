# How Bad Was My Crit in FFXIV?

Source code for [howbadwasmycritinxiv.com](https://howbadwasmycritinxiv.com),
a tool for analyzing damage variance in Final Fantasy XIV. It models critical hits, direct hits, and damage rolls to estimate how lucky a run was.

## Key features

- **Player analysis**: Calculate damage distributions for a player's recorded
  rotation and compare their actual DPS to the expected distribution.
- **Party analysis**: Analyze the party's combined damage, damage percentile,
  and the probability of achieving a faster kill time.

## Local development

Install development dependencies with `uv sync --group dev`.
The project uses direnv to load environment variables, activate the virtual
environment, and install pre-commit hooks.

See the [test suite guide](tests/README.md) for testing commands, including
browser tests.

## Running

Copy `.env.example` to `.env` and configure the following settings.
Run application and maintenance commands from the repository root.

### Environment variables

| Variable | Development | Docker | Description |
| --- | --- | --- | --- |
| `FFLOGS_TOKEN` | Required | Required | FFLogs API token. |
| `DB_URI` | Required | `/data/reports.db` | Path to the SQLite database. |
| `BLOB_URI` | Required | `/data/blobs` | Path to the analysis blob directory. |
| `DASH_DEBUG` | Required | `false` | Enable Dash debug mode. |
| `DASH_CACHE_DIR` | Beside `DB_URI` | `/data/dash-cache` | Background callback cache directory. |
| `REACT_VERSION` | `19.2.4` | `19.2.4` | React version used by Dash. |
| `LOG_LEVEL` | `INFO` | `INFO` | Python logging level. |
| `WEB_CONCURRENCY` | — | `9` | Application Gunicorn worker count. The dashboard uses one worker. |
| `ERROR_DASHBOARD_USERNAME` | Dashboard only | Required | Dashboard login username. |
| `ERROR_DASHBOARD_PASSWORD` | Dashboard only | Required | Dashboard login password. |
| `DASH_AUTH_SECRET` | Dashboard only | Required | Random secret for dashboard authentication. |

**Upgrading an existing database from v1:** Run the [database migration](docs/crit-app-v2-migration.md)
before starting the application. All retained player and party analyses need to
be fully recalculated. Analyses with stats outside the stricter validation ranges
and their dependent party analyses are removed, as their input stats were likely
incorrect.

### Development mode

Initialize the database and blob storage, then run the Dash development server.
Set `DASH_DEBUG=true` in `.env` to enable debugging.

```sh
just db-setup
uv run python -m crit_app.app
```

The app runs at [localhost:8050/analysis](http://localhost:8050/analysis).
Run `uv run python -m crit_app.errors_app` to start the private error dashboard
on port 8051 at `/errors/`.

### Docker image

The Docker image initializes or verifies storage at startup and runs both
Gunicorn servers under Supervisor in a single container. Supply the FFLogs token
and dashboard credentials in `.env` or the shell, then build and start the app.

```sh
sh deploy/up.sh
```

The script tags the image as `crit-app:<version>` using the version in
`pyproject.toml`. Increment the project version for each release.

The [Compose file](compose.yaml) publishes ports 8000 (application) and 8001
(dashboard) on localhost and mounts `./deploy-data` at `/data` in the container.
Set `CRIT_APP_DATA_DIR` to change the host storage directory and
`COMPOSE_ENV_FILES` to change the environment file used by Compose. The image
defines its internal storage paths, and Compose configures log rotation.

## Patch updates

See the [new patch checklist](docs/patch-updates.md) for updating potencies,
encounters, and other game data.
