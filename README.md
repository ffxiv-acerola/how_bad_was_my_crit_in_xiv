# How Bad Was My Crit in FFXIV?
Source code for howbadwasmycritinxiv.com

## Setup Instructions

### V2 application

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
case-insensitively. Both Dash applications use `REACT_VERSION`, which defaults
to `19.2.4` if unset. An explicitly blank version is rejected; Dash rejects
versions it does not support. A different supported version is not necessarily
compatible with the app's components.

V2 does not use a `BASE_PATH` setting: v2 resources use package-relative paths,
while `DB_URI` and `BLOB_URI` control storage locations independently. The
rotation backend still reads job data relative to the working directory, as do
the potency-generation scripts, so run the application and those scripts from
the repository root.

The example also lists the legacy Supervisor/Gunicorn settings `CRIT_APP_USER`,
`CRIT_APP_DIR`, `GUNICORN_PATH`, `CRIT_APP_WORKERS`, and
`CRIT_APP_ERRORS_WORKERS` for deployment reference. These are not read by v2
Python code. Gunicorn command-line options and Supervisor's `ENV_` substitutions
need them exported **before** those processes start; loading `.env` inside the
Python application is too late. For example, direnv can load them in an
interactive shell, but Supervisor must receive them in its own environment.

Deployment preserves the server's root `.env`; provision it on the server
before starting v2. The deployment workflow still generates the legacy
`crit_app/config.py` while the v1 services remain active.

Initialize storage with `uv run python -m crit_app_v2.db.setup`, then run the
application with `uv run python -m crit_app_v2.app`.

Encounter loading records the FFLogs damage-table Limit Break actor separately
from playable players, when present. Its legacy-compatible database row can be
used by party analysis; fights without a damage Limit Break have no actor.

Concurrent player analyses with identical inputs and build references reuse one
saved result. Different build links or selected sets create separate analyses.
Their calculations may both complete, leaving unreferenced blob files for the unused result ID.
Existing duplicate records remain accessible by their original links; reuse
chooses the matching record with the lowest analysis ID.

#### Legacy player-analysis cleanup

The Python migration
[`clean_legacy_analyses.py`](migration/clean_legacy_analyses.py)
**deletes** player reports with stats outside the current v2 ranges, their
access and creation history, and party analyses that reference those reports
and their access history. It preserves encounter rosters, error records, and
blob files. It also repairs Limit Break kill times when all playable players in
a fight agree. An ambiguous fight aborts the migration.
The migration also replaces report player names with required FFLogs player IDs,
using reviewed overrides for ambiguous legacy names and aborting when a report
cannot be resolved. The migrated schema is intended for v2; migrate at cutover
after stopping the legacy application.
This migration also adds the build URL and XIVGear selection columns, retaining
legacy provider identifiers. For a database already migrated to the v2
player-ID schema, run `uv run python -m migration.add_build_references data/reports.db`
instead, after stopping writers and backing up the database.

Run the migration checks before applying the cleanup:

```sh
uv run pytest -q tests/migration/test_legacy_cleanup.py
```

Stop application writers and back up the database first. For example, with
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
run `just db-delete` (or `uv run python -m crit_app_v2.db.setup --delete`).
The command displays the configured paths and requires typing `DELETE` in an
interactive terminal; it refuses non-interactive input.

#### Browser tests

The opt-in Playwright suite uses a temporary database and synthetic XIVGear,
FFLogs, and rotation data; it does not contact the external APIs. Install its
dependencies and Chromium, then run:

```sh
uv sync --group browser
uv run --group browser playwright install chromium
uv run --group browser pytest -q tests/crit_app_v2/e2e --run-browser
```

CI runs the browser suite separately.

See the [test suite guide](tests/README.md) for the full test layout and
commands.

### Legacy v1 application

The site uses:

- uv: venv/dep management
- gunicorn: WSGI server
- supervisor [optional]: Process control
- Nginx [optional]: HTTP web server

### Environment Variables

First, set up the necessary environment variables.

```bash
export CRIT_APP_USER="service-user" # User running the Supervisor programs
export CRIT_APP_DIR="/path/to/your/repo" # Absolute repo directory
export GUNICORN_PATH="/path/to/gunicorn" # Path to gunicorn in venv
export CRIT_APP_WORKERS=5 # (2 * N_CPU + 1)
export CRIT_APP_ERRORS_WORKERS=1
```

### config.py

Various global parameters and secrets are stored in `crit_app/config.py`.

```py
from pathlib import Path

FFLOGS_TOKEN = ""
DB_URI = Path("data/reports.db") # Path to reports.db, usually data/reports.db
BLOB_URI = Path("data/blobs") # Path to blob files, usually data/blobs
DEBUG = True # Whether to operate dash server in debug mode
DRY_RUN = False # Not really used, set to False
BASE_PATH = Path("")
ERROR_LOGIN = {"username": "password"} # Login info to access the error tracking dashboard
DASH_AUTH_SECRET = "something_long"
```

### Running with gunicorn

Two gunicorn instances are ran, one for the public-facing site (8000) and one for the private error tracking dashboard (8001). To run locally, navigate to the repo and install all dependencies using poetry

```sh
poetry install
poetry shell
```

Start the gunicorn instance by

```sh
gunicorn -w $CRIT_APP_WORKERS -b 0.0.0.0:8000 crit_app.app:server
```

and the site is locally accessible via http://localhost:8000/analysis

The error dashboard can also be accessed by running

```sh
gunicorn -w $CRIT_APP_WORKERS -b 0.0.0.0:8001 crit_app.errors_app:error_server
```

accessible via http://localhost:8001/errors.

For the v2 private error dashboard, configure `ERROR_DASHBOARD_USERNAME`,
`ERROR_DASHBOARD_PASSWORD`, and `DASH_AUTH_SECRET` in the environment or root
`.env` (see `.env.example`), along with the usual v2 settings. Run it separately:

```sh
uv run gunicorn -w $CRIT_APP_ERRORS_WORKERS -b 0.0.0.0:8001 crit_app_v2.errors_app:error_server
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
Switch the error-dashboard command in the deployment configuration only when
the v2 credentials are configured; the legacy deployment remains separate.

If desired, see the wiki for more info on creating a local server.

## New patch checklist

### Update versions

- new branch, `patch-{major}-{minor}`
- update `pyproject.toml` version to equal patch version.

### New potencies

- From the repository root, run
  `uv run python -m fflogs_rotation.job_data.potencies.potency create-new-patch NEW_PATCH REFERENCE_PATCH`
  to copy the reference patch's job files, e.g. `7_5 7_45` or `7.5 7.45`.
  Both patches must be defined in `crit_app_v2.game_data.Patch`; compiling also
  requires a balance-patch range. This overwrites
  existing destination files; add `--dry-run` to preview without writing.
  Alternatively, run `uv run just new-patch-copy 7_5 7_45 --dry-run` (omit
  `--dry-run` to copy).
- Update patch-level potencies when they are available.
- Run `uv run python -m fflogs_rotation.job_data.potencies.potency compile-potencies`
  to create the master potency CSV. Add `--verbose` to log each source file.

### New encounters/patch info

Yeah some of this is duplicated but it works.

- `./crit_app/job_data/encounter_data.py`
    - [All patches] Add new `valid_encounters`.
    - [All patches] Map `encounter_level`.
    - [Optional] `encounter_phases`, usually add later.
    - [All patches] Add new record to `patch_times` entry (UTC, ms).
    - [All patches] Add new record to `encounter_information`.
        - [Even patch] New relevant patch entry.

- `./fflogs_rotation/job_data/game_data.py`
    - [All patches] Update `patch_times` and `balance_patches`.

- `./fflogs_rotation/job_data/tinctures.py`
    - [Even patch] Add any new tinctures.

- `./fflogs_rotation/encounter_specifics.py`
    - [Optional] Handle any encounter specific considerations, usually excluding enemy damage.
    Usually have to wait to see what these are, after polling and lots of complaining.

- `./fflogs_rotation/`
    - [Optional] Any job/battle system changes
