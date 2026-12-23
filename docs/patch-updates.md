# New patch checklist

Run commands from the repository root.

## Update versions

- Create a new branch, `patch-{major}-{minor}`.
- Update the `pyproject.toml` version to match the patch version.

## New potencies

- Add the new patch and its timing and balance-patch reference data in
  [`crit_app/game_data/patches.py`](../crit_app/game_data/patches.py).
- Copy the reference patch's job potency files, for example
  `just new-patch-copy 7_5 7_45`. Both patches must be defined in
  `crit_app.game_data.Patch`. This overwrites existing destination files. Add
  `--dry-run` to preview the changes.
- Update patch-level potencies when they are available.
- Run `just write-potencies` to compile the master potency CSV.

## New encounters and game data

- [`crit_app/game_data/encounters/specs.py`](../crit_app/game_data/encounters/specs.py)
  — Add supported encounters and their levels, names, and content types.
- [`crit_app/game_data/encounters/phases.py`](../crit_app/game_data/encounters/phases.py)
  — Add named phases for supported multi-phase encounters.
- [`crit_app/game_data/encounters/exclusions.py`](../crit_app/game_data/encounters/exclusions.py)
  — Add encounter-specific excluded enemies when required.
- [`fflogs_rotation/job_data/tinctures.py`](../fflogs_rotation/job_data/tinctures.py)
  — Add new tinctures for even-numbered patches.
- [`fflogs_rotation/encounter_specifics.py`](../fflogs_rotation/encounter_specifics.py)
  — Handle any encounter-specific considerations, such as excluding enemy damage.
- [`fflogs_rotation/`](../fflogs_rotation/) — Account for any job or battle system changes.
