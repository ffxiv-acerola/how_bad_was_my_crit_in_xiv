# How Bad Was My Crit in FFXIV?
Source code for howbadwasmycritinxiv.com

## Setup Instructions

### Application

Install dependencies with `uv sync`, then copy `.env.example` to `.env` in the
repository root and set `FFLOGS_TOKEN` to your FFLogs token. All four settings
(`FFLOGS_TOKEN`, `DB_URI`, `BLOB_URI`, and `DASH_DEBUG`) are required, including
for database maintenance commands. Do not commit `.env` or share your token.

With direnv enabled, `.envrc` loads `.env` if present and installs the
pre-commit hook if needed. Run `uv sync --group dev` first to create the virtual
environment and install development dependencies. Hook installation uses
`uv run`, which may sync dependencies.

For notebook exploration, install the optional local dependencies with
`uv sync --group local`. Regular `uv run` commands retain these packages, but
an exact `uv sync` without `--group local` removes them. To retain both local
and browser dependencies, use `uv sync --group local --group browser`.

V2 loads the root `.env` regardless of the working directory. Process
environment variables take precedence. Relative `DB_URI` and `BLOB_URI` paths
are resolved from the current working directory, so absolute paths are
recommended. `DASH_DEBUG` enables debug mode only when its value is `true`,
case-insensitively. The Dash applications use `REACT_VERSION`, which defaults
to `19.2.4` if unset. An explicitly blank version is rejected; Dash rejects
versions it does not support. A different supported version is not necessarily
compatible with the app's components.

Party analyses use Dash's DiskCache background callback manager. Set the optional
`DASH_CACHE_DIR` to a writable local directory shared by Gunicorn workers in the
same container. It defaults to `dash-cache` alongside `DB_URI`. A file lock in
this directory limits party calculations to one at a time across workers.

V2 does not use a `BASE_PATH` setting: v2 resources use package-relative paths,
while `DB_URI` and `BLOB_URI` control storage locations independently. The
rotation backend still reads job data relative to the working directory, as do
the potency-generation scripts, so run the application and those scripts from
the repository root.

Initialize storage with `uv run python -m crit_app.db.setup`, then run the
application with `uv run python -m crit_app.app`.
Setup also accepts `create` explicitly; it creates a missing database, verifies
an existing schema, and prepares writable blob directories. Use
`uv run python -m crit_app.db.setup verify` to check an existing database
without creating it. An incompatible schema must be migrated manually before
starting the services. Set `LOG_LEVEL` (default `INFO`) to configure Python
application logging; logs go to standard error.

Encounter loading records the FFLogs damage-table Limit Break actor separately
from playable players, when present. Its legacy-compatible database row can be
used by party analysis; fights without a damage Limit Break have no actor.

Concurrent player analyses with identical numerical inputs reuse one saved
result. Build references are retained as provenance and do not affect analysis identity.
Their calculations may both complete, leaving unreferenced blob files for the unused result ID.
Existing duplicate records remain accessible by their original links; reuse
chooses the matching record with the lowest analysis ID.

#### Legacy player-analysis cleanup

The Python migration
[`clean_legacy_analyses.py`](migration/clean_legacy_analyses.py)
**deletes** player reports with stats outside the current v2 ranges, their
access and creation history, and party analyses that reference those reports
and their access history. It preserves retained encounter rosters, active error
tables, and blob files. It also repairs Limit Break kill times when all playable players in
a fight agree. An ambiguous fight aborts the migration.
The migration also replaces report player names with required FFLogs player IDs,
using reviewed overrides for ambiguous legacy names and aborting when a report
cannot be resolved. The migrated schema is intended for v2; migrate at cutover
after stopping the legacy application.
This migration also adds the build URL and XIVGear selection columns, retaining
legacy provider identifiers. It flags every retained player and party analysis
for recomputation and upgrades the error tables. For a database already migrated to the v2
player-ID schema, run `uv run python -m migration.add_build_references data/reports.db`
instead, after stopping writers and backing up the database.

Run the migration checks before applying the cleanup:

```sh
uv run pytest -q tests/migration/test_legacy_cleanup.py
```

Stop application writers and back up the database and blob directory first. For example, with
SQLite installed and `data/reports.db` as the intended database:

```sh
sqlite3 data/reports.db ".backup 'data/reports-before-legacy-cleanup.db'"
uv run python -m migration.clean_legacy_analyses data/reports.db 2> legacy-migration.log
```

Each cleanup step is verified in one transaction; a failure rolls back the
entire migration. Retain the backup; the migration does not delete associated
blob files. The log records the individual deleted records, kill-time repairs,
and player-ID assignments. Changes are marked `PENDING` until the final commit
or rollback message. Keep the log with the database backup; it contains player
names and analysis identifiers.

To permanently delete the database, its SQLite sidecars, and all cached blobs,
run `just db-delete` (or `uv run python -m crit_app.db.setup --delete`).
The command displays the configured paths and requires typing `DELETE` in an
interactive terminal; it refuses non-interactive input.

#### Browser tests

The opt-in Playwright suite uses a temporary database and synthetic XIVGear,
FFLogs, and rotation data; it does not contact the external APIs. Install its
dependencies and Chromium, then run:

```sh
uv sync --group browser
uv run --group browser playwright install chromium
uv run --group browser pytest -q tests/crit_app/e2e --run-browser
```

CI runs the browser suite separately.

See the [test suite guide](tests/README.md) for the full test layout and
commands.

### Running with Gunicorn

Run the public application and private error dashboard as separate processes.
For example, from the repository root:

```sh
uv run gunicorn -w 5 -b 0.0.0.0:8000 crit_app.app:server
```

The public application is accessible at http://localhost:8000/analysis.

For the v2 private error dashboard, configure `ERROR_DASHBOARD_USERNAME`,
`ERROR_DASHBOARD_PASSWORD`, and `DASH_AUTH_SECRET` in the environment or root
`.env` (see `.env.example`), along with the usual v2 settings. Run it separately:

```sh
uv run gunicorn -w 1 -b 0.0.0.0:8001 crit_app.errors_app:error_server
```

Visit http://localhost:8001/errors/ and authenticate. Edit the Resolved
checkboxes and select **Sync errors** to save edits and refresh the dashboard.
Click an Error or Traceback cell to view and copy its full text.
Saved-analysis loading errors, invalid stored encounter data, and failures to
write an analysis error are also reported through the application's Python
logger; consult the application server logs for these failures.
Use HTTPS when exposing the dashboard beyond localhost.
If an edited error changed since it was loaded, sync saves none of the edits;
reload the page and review the current errors before making changes again.

### Running the apps with Docker Compose

Set `FFLOGS_TOKEN`, `DASH_DEBUG=false`, `ERROR_DASHBOARD_USERNAME`,
`ERROR_DASHBOARD_PASSWORD`, and `DASH_AUTH_SECRET` in a local `.env` file
(see `.env.example`), then run:

```sh
docker compose up --build
```

To build and start a versioned image, install uv and run:

```sh
sh deploy/up.sh
```

The script reads the version from `pyproject.toml` and starts Compose in the
background with an image tag such as `crit-app:7.5.6.2`. A plain Compose command
defaults to `crit-app:local`; set `APP_VERSION` to select a versioned tag when
using commands such as `docker compose up` directly. Image tags can be reused,
so increment the project version for each app release.

Compose runs storage initialization once before starting Gunicorn. The app is
available at http://localhost:8000/analysis and only publishes its port on the
host's loopback interface. The private dashboard is available at
http://localhost:8001/errors/ and also only publishes to loopback. Authenticate
with the configured dashboard username and password. On a remote VPS, use an
SSH tunnel or a restricted HTTPS endpoint to access it.

Persistent data is stored in `./deploy-data` by
default; set `CRIT_APP_DATA_DIR` in the shell to an absolute host directory to
use another location. Compose supplies the corresponding `/data` paths inside
the containers, overriding paths in the environment file. Both containers
must be able to write to the host data directory.

Compose reads application settings from `.env` by default. Set
`CRIT_APP_ENV_FILE` in the shell to use another file, such as a protected file
under `/etc` on the VPS. Keep secrets out of the image and Git. Use
`docker compose logs` to read logs and `docker compose down` to stop the app;
the host data directory is retained.

If desired, see the wiki for more info on creating a local server.

## New patch checklist

### Update versions

- new branch, `patch-{major}-{minor}`
- update `pyproject.toml` version to equal patch version.

### New potencies

- From the repository root, run
  `uv run python -m fflogs_rotation.job_data.potencies.potency create-new-patch NEW_PATCH REFERENCE_PATCH`
  to copy the reference patch's job files, e.g. `7_5 7_45` or `7.5 7.45`.
  Both patches must be defined in `crit_app.game_data.Patch`; compiling also
  requires a balance-patch range. This overwrites
  existing destination files; add `--dry-run` to preview without writing.
  Alternatively, run `uv run just new-patch-copy 7_5 7_45 --dry-run` (omit
  `--dry-run` to copy).
- Update patch-level potencies when they are available.
- Run `uv run python -m fflogs_rotation.job_data.potencies.potency compile-potencies`
  to create the master potency CSV. Add `--verbose` to log each source file.

### New encounters/patch info

- `./crit_app/game_data/encounters/specs.py`
    - Add new supported encounters and their level, names, and content type.
- `./crit_app/game_data/encounters/phases.py`
    - Add named phases for supported multi-phase encounters.
- `./crit_app/game_data/encounters/exclusions.py`
    - Add encounter-specific excluded enemies when required.
- `./crit_app/game_data/patches.py`
    - Add the patch and its timing and balance-patch reference data.

- `./fflogs_rotation/job_data/tinctures.py`
    - [Even patch] Add any new tinctures.

- `./fflogs_rotation/encounter_specifics.py`
    - [Optional] Handle any encounter specific considerations, usually excluding enemy damage.
    Usually have to wait to see what these are, after polling and lots of complaining.

- `./fflogs_rotation/`
    - [Optional] Any job/battle system changes
