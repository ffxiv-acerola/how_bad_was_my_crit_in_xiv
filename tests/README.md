# Test suite

Tests are organized by the application code they exercise. A test module can
contain both isolated and integration tests; the directory identifies the
domain, not a strict test category.

- `crit_app_v2/` mirrors the v2 application domains, pages, and UI. Database
  tests use a temporary SQLite database with the production schema.
- `crit_app_v2/e2e/` contains Playwright journeys against an isolated app with
  synthetic provider responses and rotation data.
- `fflogs_rotation/` contains rotation tests and their recorded test data,
  including the existing `integration/` suite.
- `../tests_old/` contains legacy application tests. It remains in pytest's
  default discovery and may require legacy dependencies and configuration.

Run focused suites from the repository root:

```sh
uv run pytest -q tests/crit_app_v2 -m "not migration"
uv run pytest -q tests/fflogs_rotation

uv sync --group browser
uv run --group browser playwright install chromium
uv run --group browser pytest -q tests/crit_app_v2/e2e --run-browser
```

The browser suite is skipped unless `--run-browser` is supplied. CI runs it
separately.

Fixtures shared by v2 tests live in `crit_app_v2/conftest.py`; narrower
fixtures stay in the relevant subdirectory's `conftest.py`. The v2 conftest
sets test environment variables during collection, so its effects are
process-wide. The repository-root `conftest.py` registers the browser opt-in
switch, while `tests/conftest.py` provides a shared rotation fixture.

Do not move tests or fixture data solely to classify them by test type:
some rotation tests use fixed data paths, and some tests resolve paths from
their current location.
