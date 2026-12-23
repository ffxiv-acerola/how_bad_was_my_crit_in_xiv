# V1 to V2 cutover

The application entry point is `crit_app.app`, and the private error
dashboard entry point is `crit_app.errors_app`. The retired v1 code and
comparison tests are available in Git history. Database and browser migration
code remains available to migrate existing users and saved analyses.

## Before cutover

- Verify the application, rotation, migration, and browser tests pass. See the
  [test suite guide](../tests/README.md).
- Configure the new application's environment using `.env.example`, and ensure
  the Gunicorn workers share a writable DiskCache directory. Restrict dashboard
  access through the deployment's web server or network configuration.
- Rehearse the migration on a recent copy of the production database.
- Stop all application writers and retain consistent backups of the production
  database and blob directory. Keep the deployed v1 revision available for
  rollback until the migrated application is verified.

## Migrate and verify

Run the migration tests before applying the cleanup.

```sh
uv run pytest -q tests/migration/test_legacy_cleanup.py
```

After stopping all application writers and backing up the blob directory, back
up and migrate the database. For example, with `data/reports.db` as the
production database, run the following commands from the repository root.

```sh
sqlite3 data/reports.db ".backup 'data/reports-before-legacy-cleanup.db'"
uv run python -m migration.clean_legacy_analyses data/reports.db 2> legacy-migration.log
```

The migration verifies each step in a single
transaction. It removes invalid reports and their dependent records, maps
player names to player IDs, repairs reviewed encounter data, updates the error
schema, adds build-reference columns, and flags retained player and party
results for recomputation. A failure rolls back the entire transaction. The log
records individual deletions, repairs, and player-ID assignments, so keep it
with the backup. Associated blob files are retained.

For a database already migrated to the v2 player-ID schema that lacks the
build-reference columns, run
`uv run python -m migration.add_build_references data/reports.db` after stopping
writers and backing up the database.

Start the v2 application with the migrated database and blob directory.
Verify representative stored player and party links, a new player and party
analysis, the error dashboard, and browser-local gearset and history migration.
The first access to a retained analysis may require FFLogs data again. Keep the
v1 backup in case an older report is no longer available.

If rollback is necessary, stop v2 and restore the pre-cutover database and
blob directory together with the v1 code and runtime configuration. The schema
migration is intended for the v2 application.
