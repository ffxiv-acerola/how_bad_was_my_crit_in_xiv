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
| `ENABLE_ERROR_DASHBOARD` | — | `true` | Start the error dashboard Gunicorn server. |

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
Gunicorn servers under Supervisor in a single container by default. Build the
image from the repository root using the version in `pyproject.toml`.

```sh
docker build -t "crit-app:$(uv version --short)" .
```

Increment the project version for each release.

#### Example Compose deployment

Use the image tag from your build and supply `FFLOGS_TOKEN` in `.env` or the
shell. Adjust the host volume and port bindings for your deployment.

```yaml
services:
  app:
    image: crit-app:7.5.6.2
    environment:
      FFLOGS_TOKEN: ${FFLOGS_TOKEN:?Set FFLOGS_TOKEN}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      WEB_CONCURRENCY: ${WEB_CONCURRENCY:-9}
      # Set to false for non-production use.
      ENABLE_ERROR_DASHBOARD: "${ENABLE_ERROR_DASHBOARD:-true}"
    volumes:
      - ./deploy-data:/data
    ports:
      - "127.0.0.1:8000:8000"
      - "127.0.0.1:8001:8001"
    restart: unless-stopped
    stop_grace_period: 75s
    logging:
      driver: local
      options:
        max-size: "10m"
        max-file: "3"
```

Save the configuration as `compose.yaml` in your deployment directory and run
`docker compose up -d`. The app is served on port 8000 and the error dashboard
on port 8001 when enabled.

The error dashboard reads from error tables in the application database to surface errors in a more human readable way for operational monitoring. This dashboard is generally not needed for non-production use. The error dashboard is ran on port 8001, which can have a different access policy if used in a production setting.

## Patch updates

See the [new patch checklist](docs/patch-updates.md) for updating potencies,
encounters, and other game data.
