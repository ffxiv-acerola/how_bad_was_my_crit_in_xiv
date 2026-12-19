# V1 to V2 cutover

The application entry point is `crit_app.app`, and the private error
dashboard entry point is `crit_app.errors_app`. The retired v1 code and
comparison tests are available in Git history. Database and browser migration
code remains available to migrate existing users and saved analyses.

## Before cutover

- Verify the application, rotation, migration, and browser tests pass. See the
  [test suite guide](../tests/README.md).
- Configure the new application's environment using `.env.example`, including
  the error dashboard credentials and a writable DiskCache directory shared by
  Gunicorn workers.
- Rehearse the migration on a recent copy of the production database. See the
  [database migration instructions](../README.md#legacy-player-analysis-cleanup).
- Stop all application writers and retain consistent backups of the production
  database and blob directory. Keep the deployed v1 revision available for
  rollback until the migrated application is verified.

## Migrate and verify

Run `migration.clean_legacy_analyses` on the backed-up production database as
specified in the README. The migration verifies each step in a single
transaction. It removes invalid reports and their dependent records, maps
player names to player IDs, repairs reviewed encounter data, updates the error
schema, and flags retained player and party results for recomputation.

Start the v2 application with the migrated database and blob directory.
Verify representative stored player and party links, a new player and party
analysis, the error dashboard, and browser-local gearset and history migration.
The first access to a retained analysis may require FFLogs data again. Keep the
v1 backup in case an older report is no longer available.

If rollback is necessary, stop v2 and restore the pre-cutover database and
blob directory together with the v1 code and runtime configuration. The schema
migration is intended for the v2 application.
