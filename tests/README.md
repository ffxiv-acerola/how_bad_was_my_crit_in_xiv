# Test suite

Tests are organized by the application code they exercise. A test module can
contain both isolated and integration tests; the directory identifies the
domain, not a strict test category.

- `crit_app/` mirrors the v2 application domains, pages, and UI. Database
  tests use a temporary SQLite database with the production schema.
- `crit_app/e2e/` contains Playwright journeys against an isolated app with
  synthetic provider responses and rotation data.
- `fflogs_rotation/` contains rotation tests and their recorded test data,
  including the existing `integration/` suite.
- `migration/` tests the upgrade of legacy database records and schemas.

Run focused suites from the repository root:

```sh
uv run pytest -q
uv run pytest -q tests/crit_app
uv run pytest -q tests/fflogs_rotation
uv run pytest -q tests/migration

uv sync --group browser
uv run --group browser playwright install chromium
uv run --group browser pytest -q tests/crit_app/e2e --run-browser
```

The browser suite is skipped unless `--run-browser` is supplied. CI runs it
separately.

Local exploratory tests under the Git-ignored `tests/devtools/` directory are
excluded from default test discovery.

Fixtures shared by v2 tests live in `crit_app/conftest.py`; narrower
fixtures stay in the relevant subdirectory's `conftest.py`. `tests/conftest.py`
sets isolated test environment variables during collection and provides a shared
rotation fixture. The repository-root `conftest.py` registers the browser opt-in
switch.

Do not move tests or fixture data solely to classify them by test type:
some rotation tests use fixed data paths, and some tests resolve paths from
their current location.
