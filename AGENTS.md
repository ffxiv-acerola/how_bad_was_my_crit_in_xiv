# Development Guide

## Direction

Active application development is in `crit_app_v2`, which uses Dash Mantine
Components (DMC) for its UI. `crit_app` is the legacy application and is kept
separate while the replacement is built.

- Do not add DBC components, Bootstrap-specific callback properties, or
  framework adapter layers to `crit_app_v2`.
- Do not import legacy application pages, cards, callbacks, or UI helpers into
  `crit_app_v2`. Extract framework-independent logic into a v2 domain module
  when it is needed.
- The application root must keep a `dmc.MantineProvider` above
  `dash.page_container` so every page has Mantine context.
- Use DMC-native component APIs. Selects use `data`; input validation uses
  `error`.

## Architecture: Organize by Domain

Code is organized around data types and transformations. Player and party
analysis are workflows that compose shared domain functionality.

Preferred dependency direction:

```text
Dash pages/callbacks -> DMC UI components -> domain modules
                                               -> persistence/API adapters
```

Domain modules do not import Dash, DMC, DBC, or other presentation code.
Reusable data validation, provider transformations, and calculations belong in
domain modules, not `pages/`, card builders, or callback modules. Provider
modules may depend on external API clients to fetch data, then normalize it into
framework-independent models.

The active v2 package is organized by domain and responsibility:

```text
crit_app_v2/
    game_data/
        jobs.py           # Job enum and job reference metadata
        roles.py          # Role enum and role metadata
        stats.py          # Stat enums, metadata, ranges, and required stats
        patches.py        # Patch metadata
        encounters/       # Encounter metadata, phases, and exclusions
        region/           # Region metadata
    build_providers/
        models/
            models.py         # Shared provider, URL, stats, and internal-build models
            etro_models.py    # Etro response and loaded-build models
            xivgear_models.py # Loaded XIVGear sheet and set models
        build_dispatch.py    # Provider URL validation and build loading
        build_reference.py   # Player build provenance
        party_builds.py      # Independent batch loading for party players
        etro.py              # Etro API access and response transformation
        xivgear.py           # XIVGear API access and response transformation
        errors.py            # Typed provider errors
        form_validation.py   # Incomplete job-stat form validation
    fflogs_encounters/
        models.py               # Validated URLs and normalized encounters
        client.py               # FFLogs GraphQL client
        encounters.py           # Fetching and normalizing reports and fights
        encounter_preparation.py # Verify browser references and load trusted data
        errors.py               # Typed FFLogs errors
        queries/                # GraphQL queries
    player_analysis/
        preparation/      # Player inputs, validated context, and pre-flight
        calculation/      # Rotation tables, calculations, and distributions
        persistence/      # Player result loading, compaction, and saving
    party_analysis/
        preparation/      # Prepared party, roster invariants, and validation
        calculation/      # Party calculations and distributions
        persistence/      # Prior lookup and saved party loading and saving
        workflow.py       # Coordinate calculation and persistence
        runs.py           # Background execution and progress
        diagnostics.py    # Shared analysis diagnostics
    gearsets/
        models.py         # SavedGearset and GearsetLibrary (ID-keyed, strict)
        legacy.py         # Migration from the legacy browser-store format
        storage.py        # Library <-> dcc.Store serialization
        errors.py         # Typed library operation errors
    db/
        connection.py     # SQLite connection and transaction management
        schema.py         # Database schema
        encounter.py      # Encounter persistence mapping and queries
        player_analysis.py # Player-analysis persistence and queries
        party_analysis.py # Party-analysis persistence and queries
        analysis_blobs.py # Rotation and distribution blob storage
        errors.py         # Analysis error persistence
        access.py         # Analysis access persistence
        setup.py          # Database and blob-store initialization
    analysis_history/     # Browser analysis-history models and storage
    figures/              # Analysis result visualizations
    ui/                   # DMC components and presentation adapters
    callbacks/            # Callback modules imported by pages (e.g. gearsets.py)
    pages/                # Dash pages and callbacks
```

`game_data`, provider and FFLogs models, and player and party analysis modules
should remain framework-independent and usable by pages, tests, scripts, and
persistence without a Dash app. UI modules may depend on these domain packages,
but domain code must not depend on UI modules.

## Pydantic Domain Models

Use Pydantic v2 models at boundaries where raw form, external API, or database
data becomes trusted application data.

- Validate each business rule at the earliest appropriate domain boundary and
  avoid repeating it later in the same trusted workflow. Live draft validation
  may repeat a rule to provide immediate feedback; always validate submitted
  browser values again on the server against trusted data before analysis.

- Keep a complete domain model strict: required stats should not become
  optional merely because a Dash form begins blank.
- Validate a complete model at submit/analysis boundaries. Re-validate raw
  submission data as a strict domain model immediately before analysis,
  persistence, or another trusted-domain workflow.
- Keep incomplete form state separate from complete domain models. When live
  field feedback is needed, use a framework-independent draft validator with a
  typed result; callbacks render those results but do not define or duplicate
  validation rules.
- Use `StrEnum` or equivalent string-valued enums for values shared with Dash,
  JSON, and SQLite.
- Keep cross-field invariants in model validators.
- Keep deterministic reference data out of persisted models unless it is a
  user-entered fact.
- Map Pydantic models to database rows in a persistence/mapper layer rather
  than coupling UI components or SQL directly to models.

### Job and build models

Reference data lives in `crit_app_v2.game_data`. Use enum keys to represent
relationships between specs, then resolve those keys explicitly through the
corresponding registry where needed. For example, `JobSpec.role` refers to a
`Role`, `JobSpec.main_stat` refers to a `MainStats`, and `RoleSpec.speed_stat`
refers to a `SpeedStats` entry. Avoid embedding another spec object in a spec.

`crit_app_v2.game_data.stats.STAT_INPUTS` is the canonical source for stat
ranges. UI code, draft validation, and model definitions must derive their
limits from it rather than duplicate constants.

The public provider models are exported from
`crit_app_v2.build_providers.models` and `crit_app_v2.build_providers`. These
include `BuildUrl`, `RoleBuildStatsModel`, `InternalBuild`, `LoadedEtroBuild`,
`LoadedXivGearBuild`, and `ValidatedRoleBuild`. `BuildUrl` validates a supported
provider URL and classifies its provider. `ValidatedRoleBuild` combines a role
with complete stats and enforces the canonical ranges and role-specific
Tenacity rules; use it as the reusable per-player build model in player and
party analysis.

`RoleBuildStatsModel` represents normalized provider stats without range or
role-specific Tenacity validation. Apply `ValidatedRoleBuild` at a trusted
analysis boundary, where the role is known.

Loaded provider-build outputs are role-level: a job may be used internally to
select provider stat fields, but do not expose it as the loaded build's output.
For XIVGear, preserve the original URL and response-relative selected index;
loaded set records preserve their indexes in the API response.

Etro responses are validated with `EtroBuildResponse` at the provider boundary.
The model validates fields used for processing and the required job/role stats
while ignoring unrelated response fields and parameters. XIVGear responses are
validated with `XivGearResponse`, which preserves separator positions and
requires only fields used for each set's job and role. Both models
ignore unrelated provider response fields.

### Draft form validation

A browser form may be incomplete while it is being edited; do not weaken a
complete Pydantic model to represent that temporary state. Draft validation may
accept transient input values such as `None` for an untouched field and `""`
for a field the user cleared. Return field-oriented errors keyed by domain
enums (for example, `Stats`) so UI adapters can map feedback to components
without duplicating validation rules.

Dash callbacks should gather component values into an explicit mapping keyed by
the relevant domain enum, call the draft validator, and map its result to DMC
properties such as `InputWrapper.error`. Keep callback argument order and
positional output wiring in the UI adapter; do not make domain validation rely
on argument order or dictionary iteration order.

UI adapters may hide fields that do not apply to the selected role. Draft
validation should ignore stale values for hidden, non-applicable fields, and
submission adapters should omit those values so strict domain validation sees
only role-valid stats. A successful draft result does not replace strict model
validation at the trusted-workflow boundary.

Tenacity rules are domain invariants:

- Tanks require Tenacity.
- Non-tanks must not provide Tenacity.

`player_analysis.preparation.models.PlayerAnalysisStats` composes a
`ValidatedRoleBuild` with the selected job and party bonus. It exposes flat
stat accessors for analysis code; keep job/role agreement in this model and
keep derived calculations such as party bonus and weapon delay in
framework-independent analysis code.

Role and stat metadata must be framework-independent and must not contain
`html.*`, `dbc.*`, or `dmc.*` components. UI adapters resolve metadata and turn
it into framework-specific labels, tooltips, and controls.

## Saved Gearsets

Saved gearsets are identified by a stable UUID, never by list position or name
(names may repeat). `GearsetLibrary` is immutable, holds at most 25 sets, and
keeps `default_id` as an ID reference, so deleting a set cannot shift the
default. Selection (`selected-gearset-id`) is UI state and is never persisted.

- The library persists in the `gearset-library` local store. The legacy app's
  `saved-gearsets` and `default-gear-index` stores are read once for migration
  and never modified.
- Selecting a gearset loads it through `loaded-job-build` as an `InternalBuild`,
  the same path used by Etro and XIVGear builds.
- The default gearset is applied on page load only when the layout passes
  `apply_default_gearset=True`; a saved analysis must pass `False` so its stats
  are never overwritten.
- Do not pass an explicit `None` for Mantine style props such as `bg` on
  `dmc.TableTr`: the row silently fails to render. Omit the prop instead.

## Build Providers and Persistence

Etro and XIVGear parsing should produce typed domain data or typed errors, not
component-specific tuples, feedback elements, hidden flags, or validation
booleans. UI callbacks decide how to render a successful result or error.

Player analyses can retain build provider and URL references, including a
selected XIVGear index. Preserve these through the explicit report schema and
persistence mapping; do not silently discard a selected index.

Pydantic-to-row and row-to-Pydantic conversions belong in the corresponding
`crit_app_v2.db` domain module. Keep those mappings out of Dash callbacks and
analysis models. Queries should select named columns and convert database
records into typed models at the persistence boundary.

### Encounter data and analysis preparation

FFLogs responses are normalized into `fflogs_encounters.models.Encounter` and
`EncounterPlayer` on the server. Browser stores are presentation state, not a
trusted source for encounter roster, job, role, pets, or excluded enemies.

- On a successful analyzable encounter load, persist the validated
  `Encounter` with `db.encounter.save_encounter`.
- At analysis submission, compare the current URL with the loaded encounter
  identifiers, then load the trusted encounter with `db.encounter.load_encounter`.
  Use that model to validate the selected player and role and derive analysis
  inputs.
- Replace a fight's encounter rows atomically when saving its roster, so stale
  participants do not remain in the database.
- Use `fflogs_encounters.encounter_preparation.prepare_encounter` for the shared
  URL and trusted-encounter boundary. Keep phase normalization and validation
  in preparation and prepared models, not duplicated in callbacks.
- Use `EncounterPlayer` for a human player and stable player IDs to associate
  builds and results. Use actor or participant for arbitrary FFLogs actors; pets
  and Limit Break are not player build inputs. Duplicate player names and jobs
  must not change identity.
- `PlayerAnalysisInput` pairs an encounter player with `PlayerAnalysisStats`.
  `PreparedPlayerAnalysis` adds validated encounter, phase, and level context.
  `PreparedPartyAnalysis` owns the shared context and exactly one input for
  each trusted roster player; `player_analyses()` supplies the corresponding
  prepared player contexts.
- Party preparation validates the raw stat payload shape and identifiers,
  roster coverage, and each player's complete build before any prior-result
  lookup or calculation. Derive job, role, level, and party bonus from trusted
  encounter and reference data. Return typed preparation errors for callbacks
  to translate into safe feedback; presentation statuses do not replace
  server-side validation.

### Player and party analysis workflows

- Keep player preparation, calculation, and persistence independently callable
  so standalone and party workflows can compose them in different orders.
  Callbacks orchestrate these boundaries; database mapping stays in `db/`.
- Player calculation returns full-resolution results. Compaction belongs to
  persistence for display and percentile calculations. A party calculation
  must retain full-resolution player results through clipping and aggregation
  before compacting or saving them; compact saved player distributions are not
  a substitute for the inputs to party aggregation. Player display results use
  active-time DPS; a calculation normalized to total damage cannot be saved as
  an active-time DPS distribution without the appropriate conversion or
  recalculation.
- Provider references are not part of numerical analysis identity. Prior-player
  lookup matches encounter, player, phase, stats, and party bonus independently
  of provider metadata. The party quick-load tool supplies stats only; it does
  not track or persist build provenance for party submission. A matching player
  analysis may be reused even if it already has a provider reference.
- The party workflow currently prepares the full roster and finds matching
  player and party analyses; full calculation, clipping, aggregation, and party
  result loading remain future work. When loading a saved party, check the
  party and all linked player redo flags before invoking individual refreshes:
  if any needs recomputation, rebuild the entire party and its player results.
  Otherwise load the saved display results. The current player save API does
  not yet provide the complete party recomputation and clipping workflow; extend
  its contracts as needed rather than pushing player persistence into the outer
  loop. Keep each calculation associated with the correct prepared player.

### Party build entry

- Reuse shared player stat inputs and draft validation. Group player builds by
  role, identify rows and forms by player ID, and show concise per-player
  readiness feedback. Submitted values still pass strict preparation.
- Batch gearset loading is optional: silently skip empty links, process other
  players independently, and collect issues for dismissible feedback. Require
  a specific XIVGear set, validate provider output and role, and overwrite a
  player's stat fields on a successful fetch. Preserve existing form values for
  unsuccessful or skipped entries.
- Prefer Python callbacks for routine form and batch-fetch behavior, with
  loading feedback for work that may take time. The quick-build table should
  support pasting multiple rows of links and visually fit the DMC interface.

### V1 to V2 Migration

- At cutover, flag every retained v1 player analysis to redo both its rotation
  and DPS distribution, and flag retained party analyses for recomputation.
  This is a migration requirement, not a guarantee provided by the current
  cleanup scripts. Do not load legacy rotation or distribution blobs as v2
  results; rebuild them before clearing their respective flags.
- `migration/clean_legacy_analyses.py` cleans the legacy database in a verified
  transaction: it removes invalid-stat player analyses and dependent parties,
  repairs reviewed encounter data, and maps legacy player names to player IDs.
  Ambiguous or inconsistent mappings abort and roll back the migration.
- The cleanup retains valid report data and analysis IDs; legacy non-tank
  secondary Strength values may remain in those rows and are ignored when
  reconstructing builds and matching analyses. New v2 analyses do not need them.
- The cleanup rebuilds `report` with player IDs and nullable build-reference
  fields. `migration/add_build_references.py` upgrades an existing v2 report
  schema with nullable URL and selected-index fields. Neither can recover a
  XIVGear set index that v1 did not persist.
- Browser-local gearsets and analysis history have separate legacy readers.
  Gearset migration validates records against v2 rules and skips invalid ones;
  legacy browser stores remain untouched. Keep the database migration and its
  tests under `migration/` and `tests/migration/` aligned with the cutover plan.

## Implementation Practice

- Add a concise module docstring at the top of every Python module in
  `crit_app_v2/`. Document classes and functions, including private helpers,
  with short descriptions of their purpose. Provider and domain APIs should
  generally use numpydoc sections for meaningful parameters, return values, and
  exceptions; dataclasses may use numpydoc or a clear general description. Dash
  pages, callbacks, and UI components may use concise general descriptions.
- Keep docstrings aligned with implemented behavior, signatures, return values,
  and propagated or normalized exceptions. Mark empty modules and unfinished
  functions as placeholders rather than describing intended functionality as
  implemented.
- Saved distribution blobs contain Python pickle references. When moving a
  persisted class, provide a compatible import path or explicitly migrate and
  verify affected blobs before removing the old path.
- Keep the v2 application package independently runnable. Configure its Dash
  pages folder explicitly and use v2-qualified imports.
- Prefer `dmc.Container` for page width, `dmc.Paper` for semantic sections,
  `dmc.Grid`/`dmc.GridCol` for responsive field layouts, and
  `dmc.Stack`/`dmc.Group` for spacing and local alignment.

## Testing

Tests describe behavior this project owns. A reader should be able to tell from
a test's name and docstring which rule of our code it protects.

### What to test

Test code we wrote, at the boundary where it can fail:

- Custom validators and cross-field invariants (`field_validator`,
  `model_validator`), including each rejecting case and one accepting case, so a
  validator that rejects everything cannot pass.
- Edges of our own models: inclusive boundaries and just-outside values,
  derived from canonical `STAT_INPUTS` rather than repeated constants.
- Provider and FFLogs parsing against realistic payloads, including the nulls,
  missing groups, and float timestamps the external API actually sends. Prefer
  one parameterized test of several payloads over several near-identical tests.
- Error classification: every typed error category a function can raise, and
  that internal detail does not reach user-facing messages.
- Our own serialization contracts, such as store payloads and pickled blobs,
  round-tripped through the public save/load functions rather than file names.
- Persistence mapping and queries, including the not-found and error branches.
- Server-side trust boundaries: a callback must validate against the server's
  record, not browser state. Test each rejection path, not just success.
- Callback logic (branching, `PreventUpdate`, error handling), not component
  structure.

### What not to test

Do not write tests whose outcome is decided by a library or a declaration:

- Pydantic's own behavior: a required field is required, type coercion,
  `frozen` immutability, `extra="forbid"`, `str_strip_whitespace`, or a type
  annotation rejecting `None`. Test a model only through a rule we wrote. A test
  that "rejects a missing value" usually fails on the type check before any of
  our code runs.
- Dash, DMC, SQLite, `pickle`, or standard-library behavior (a component keeps
  the props it was given, `with sqlite3.Connection` commits).
- Constants and re-exports: values restating their own definition, or `__all__`
  mirrors.
- Implementation details: exact SQL text, table or column counts, request
  timeouts and headers, GraphQL text, tuple column order, and component child
  indexes. Assert the behavior, and compare to the shared helper (for example
  `build_error_message(error)`) rather than re-pinning message text that is
  already tested once.
- Rules already enforced and tested by a domain model. A callback or UI test
  must not re-test stat ranges or Tenacity rules; test only what the adapter
  adds, such as that an error reaches the correct output.

Before adding a test, check whether a domain test already covers the rule. Test
each rule once, in the lowest layer that owns it. If two models duplicate a
rule, consolidate the code instead of testing it twice.

### Structure and fixtures

- Store tests under `tests/`, mirroring the source directory structure. For
  example, tests for `crit_app_v2/build_providers/models/etro_models.py` belong
  under `tests/crit_app_v2/build_providers/models/`. Do not add test modules
  inside application packages.
- Keep test module basenames unique across test directories; the test
  directories are not Python packages, so pytest can otherwise import the wrong
  module. Test modules cannot import from each other; put shared builders in a
  `conftest.py` fixture.
- Shared fixtures live in `tests/crit_app_v2/conftest.py` (for example
  `app_database`, which creates the production schema in a temporary database
  and points the app at it) or a `conftest.py` in the relevant directory.
- Database tests use `create_tables` from `crit_app_v2.db.schema` through those
  fixtures, never a hand-written schema. The schema in `crit_app_v2/db/schema.py`
  matches the production schema from the legacy `crit_app/db_setup.py` on `main`
  and is the source of truth.
- Mock at the module boundary (for example the module's `requests.post` or a
  page's `load_encounter`), not deeper. Use `pytest.fail` in a stub to assert a
  step must not be reached.
- Tests that compare `crit_app_v2` with the legacy `crit_app` must be marked
  `@pytest.mark.migration` and are deleted after cutover. Run without them with
  `pytest -m "not migration"`.
- Dash callbacks are tested by calling the function with explicit keyword
  arguments, and `ctx` is patched only where a callback branches on it. Avoid
  walking component trees; prefer one app-wiring test (every static callback
  ID exists in the layout) over per-component ID assertions. Keep structural
  assertions only for accessibility and known regressions.
- Use browser tests for interactions that cannot be established by calling a
  callback, such as multi-row paste and dynamic form behavior. The opt-in suite
  is under `tests/crit_app_v2/e2e/` and runs with `pytest --run-browser`.

### Conventions

- Give every test function a short docstring describing the behavior or case it
  covers.
- Add explicit, brief, human-readable `ids` to every parameterized case; for
  stacked parametrization, provide IDs for each dimension.
- Add tests for new strict-model validators, draft validation, provider parsing,
  reference-data completeness, domain transformations, and persistence mapping
  before wiring them into pages.
- Cover error and not-found branches of new public functions, not only the
  success path. A function with no test for its failure modes is incomplete.
- A new bug fix starts with a failing test that reproduces it.

### Code Quality Checks

Install the development tools with `uv sync --group dev`. For changed v2 code,
run the relevant checks before considering the work complete:

```bash
uv run ruff check <changed paths>
uv run ruff check --select I <changed paths>
uv run ruff format --check <changed paths>
uv run basedpyright <changed Python modules>
uv run pytest -q <relevant test paths>
```

`pre-commit` also runs linting, import sorting, formatting,
docstring formatting, and basic file checks; run it on changed files with
`uv run pre-commit run --files <changed paths>`.

The current package-wide BasedPyright check reports existing errors. Check
changed modules and do not introduce new type errors; do not silence
diagnostics or weaken checks just to make a run pass. DMC currently has no type stubs, so its missing-stub warning may remain.
