# Development guide

## Maintaining this guide

If a change makes existing guidance inaccurate, correct or remove it in the
same change. Routine features and fixes need no guide update.

Before adding a rule, ask whether a competent agent reading the relevant code
and tests could reasonably make the wrong decision without it. If so, prefer
clarifying an existing rule over adding another. Otherwise, document the
behavior in docstrings or tests.

## Architecture in `crit_app`

Organize code by domain. Player and party workflows compose shared preparation,
calculation, and persistence functions. Keep those steps independently callable.

- Keep domain code independent of Dash and UI components. Providers normalize
  external responses into typed data or raise typed errors. Callbacks gather
  inputs, coordinate work, and translate results into safe user feedback.
- Use Dash Mantine Components (DMC) and its native APIs throughout the UI.
  Keep `MantineProvider` above `dash.page_container`. Avoid Bootstrap components
  and framework adapters.
- Map named database columns to and from domain models in `crit_app.db`.
  Derive reference metadata from `game_data` instead of persisting copies.
  Prefer string-valued enums for identifiers shared by Dash, JSON, and SQLite.

## Validation in `crit_app`

Use Pydantic v2 where raw form, API, or database values enter a trusted
workflow. Keep complete models strict and cross-field invariants in model
validators. Validate each rule at the earliest boundary with enough context,
then reuse the validated model.

**Live form feedback is an exception.** A framework-independent draft validator
may repeat a rule to give immediate feedback while fields are incomplete.
Share limits from `game_data.stats.STAT_INPUTS`. Callbacks map typed field
errors to controls and omit stale values from hidden, inapplicable fields.
Always validate the submitted values again on the server. A successful draft
check never authorizes analysis.

- Normalized provider stats (`RoleBuildStatsModel`) still need range and
  role-specific checks. Use `ValidatedRoleBuild` once the role is known.
- Treat browser stores as untrusted. Use `prepare_encounter` to check the
  submitted URL and reload the server's encounter. Derive job, role, level,
  and party bonus from trusted data. Match players by stable ID, even when
  names or jobs repeat. Validate the entire submitted roster and builds
  before looking up prior results or calculating.

## Analysis and saved data in `crit_app`

- Keep full-resolution player results through party clipping and aggregation.
  Compact only for persistence. Distinguish total damage from active-time DPS
  when saving player distributions.
- Check party and linked player redo flags together before refreshing any
  player. If recomputation is required, rebuild the party and its players as
  a unit.
- Preserve player build provenance, including the original XIVGear response
  index, across save and load. Exclude provenance from numerical cache keys.
- Identify saved gearsets by UUID. Never apply a default gearset over the
  stats of a saved analysis.
- Pickled results reference Python import paths. When moving persisted classes,
  preserve the old import path or migrate and verify affected blobs first.

## Python documentation

In `crit_app`, give each module a concise purpose docstring. Document classes
and functions, including private helpers. Use numpydoc sections for meaningful
parameters, returns, and exceptions in domain and provider APIs. Short prose
usually suffices for dataclasses, UI components, pages, and callbacks.

Keep docstrings consistent with signatures, behavior, and errors callers
receive. Mark placeholders explicitly. Explain non-obvious constraints where
a future maintainer would encounter them.

## Testing

- Start bug fixes with a failing regression test. Test each project rule at
  the lowest layer that owns it. Cover accepting and rejecting cases, boundary
  values, errors, and missing records. Avoid testing library behavior,
  declarations, or implementation details.
- Exercise provider parsing with realistic payloads and serialization through
  public save/load functions. Test server rejection of stale or tampered input.
  Mock at module boundaries.
- Call callbacks directly with keyword arguments to test branching and error
  mapping. Reserve browser tests for interactions that require a browser.
  Limit component structure assertions to wiring, accessibility, and regressions.
- Mirror source paths under `tests/`. Keep test module basenames unique.
  Share fixtures through `conftest.py` instead of importing other test modules.
  Use the production schema through `app_database` for application database tests.
- Give each test a short behavior docstring and every parameterized case a
  brief, readable ID, including each dimension of stacked parametrization.

## Checks

Install development tools with `uv sync --group dev`. Run relevant checks on
changed files and avoid introducing or suppressing type errors.

```bash
uv run ruff check <changed paths>
uv run ruff check --select I <changed paths>
uv run ruff format --check <changed paths>
uv run basedpyright <changed Python modules>
uv run pytest -q <relevant test paths>
uv run pre-commit run --files <changed paths>
```

For browser interactions, run the opt-in suite with `just test-browser`.
