"""Compile potency tables and create potency files for a new patch."""

import argparse
import logging
import shutil
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import pandas as pd

from crit_app_v2.game_data import BALANCE_PATCH_RANGES, Patch

_logger = logging.getLogger("potency-cli")
_logger.propagate = False


def compile_potencies() -> None:
    """Compile job potency CSVs with their balance-patch validity ranges.

    An existing compiled CSV is moved to a date-prefixed backup.

    Raises
    ------
    ValueError
        If a source filename contains an undefined patch or no CSVs are found.
    KeyError
        If a source patch has no balance-patch validity range.
    OSError
        If a file cannot be read, moved, or written.
    """
    job_potency_path = Path("fflogs_rotation/job_data/potencies")
    compiled_potency_path = Path("fflogs_rotation/job_data")

    potency_df_list = []
    for p in job_potency_path.glob("**/*.csv"):
        _logger.debug("Reading %s", p)
        # Get patch X.Y from X_Y-JobName.csv
        patch = Patch(p.stem.split("-")[0].replace("_", "."))

        # Be explicit with schema so no funny typing happens.
        potency_df = pd.read_csv(
            p,
            dtype={
                "job": "object",
                "ability_id": "Int64",
                "ability_name": "object",
                "level": "Int64",
                "buff_id": "object",
                "base_potency": "Int64",
                "damage_type": "object",
                "combo_bonus": "Int64",
                "combo_potency": "Int64",
                "positional_bonus": "Int64",
                "positional_potency": "Int64",
                "combo_positional_bonus": "Int64",
                "combo_positional_potency": "Int64",
                "potency_falloff": "object",
            },
        )
        # Assign balance-validity bounds from canonical patch metadata.
        patch_range = BALANCE_PATCH_RANGES[patch]
        patch_start = patch_range.start.number
        patch_end = patch_range.end.number
        potency_df["valid_start"] = patch_start
        potency_df["valid_end"] = patch_end

        potency_df_list.append(potency_df)

    compiled_potencies = pd.concat(potency_df_list).sort_values(
        ["job", "valid_start", "ability_id", "buff_id"], kind="stable"
    )

    # Archive prior potency csv with date-prefixed filename
    if (compiled_potency_path / "potencies.csv").exists():
        today = datetime.today().strftime("%Y-%m-%d")
        archived_path = shutil.move(
            compiled_potency_path / "potencies.csv",
            compiled_potency_path / f"{today}-potencies.csv",
        )
        _logger.info("Moved existing potencies to %s", archived_path)

    compiled_potencies.to_csv(compiled_potency_path / "potencies.csv", index=False)


def create_new_patch(
    new_patch: Patch, reference_patch: Patch, dry_run: bool = False
) -> None:
    """Copy the reference patch's job files, optionally without writing anything.

    Parameters
    ----------
    new_patch
        Defined patch for the destination files.
    reference_patch
        Defined patch whose job files are copied.
    dry_run
        Print the planned copies without creating or replacing files.

    Raises
    ------
    ValueError
        If either patch is undefined.
    FileNotFoundError
        If no files exist for the reference patch.
    OSError
        If a copy fails.
    """
    job_csv_path = Path("fflogs_rotation/job_data/potencies")
    new_patch_name = Patch(new_patch).value.replace(".", "_")
    reference_patch_name = Patch(reference_patch).value.replace(".", "_")

    reference_files = list(job_csv_path.glob(f"**/{reference_patch_name}-*.csv"))
    if not reference_files:
        raise FileNotFoundError(
            f"No potency files found for patch {reference_patch_name}."
        )

    _logger.info("%s -> %s", reference_patch_name, new_patch_name)
    for p in reference_files:
        job = p.stem.split("-")[1]
        new_patch_file_name = p.parent / f"{new_patch_name}-{job}.csv"
        print(f"{p} -> {new_patch_file_name}")
        if not dry_run:
            shutil.copy(p, new_patch_file_name)


def _patch_argument(value: str) -> Patch:
    """Parse a defined patch from either dotted or underscore notation.

    Parameters
    ----------
    value
        Patch identifier supplied on the command line.

    Returns
    -------
    Patch
        Matching patch enum member.

    Raises
    ------
    argparse.ArgumentTypeError
        If the patch is not defined.
    """
    try:
        return Patch(value.replace("_", "."))
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"Unknown patch: {value}") from error


def main(argv: Sequence[str] | None = None) -> int:
    """Parse potency commands and execute the selected operation.

    Parameters
    ----------
    argv
        Command-line arguments, or ``None`` to use the process arguments.

    Returns
    -------
    int
        Zero after the command completes successfully.

    Raises
    ------
    SystemExit
        If arguments are invalid or help is requested.
    ValueError, KeyError, OSError
        If the selected potency operation fails.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    compile_parser = commands.add_parser(
        "compile-potencies", help="Compile all job potency files."
    )
    compile_parser.add_argument(
        "--verbose", action="store_true", help="Log each potency file read."
    )
    new_patch_parser = commands.add_parser(
        "create-new-patch", help="Copy a reference patch's job potency files."
    )
    new_patch_parser.add_argument(
        "new_patch", type=_patch_argument, help="Defined new patch, e.g. 7_5."
    )
    new_patch_parser.add_argument(
        "reference_patch",
        type=_patch_argument,
        help="Defined reference patch, e.g. 7_45.",
    )
    new_patch_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned copies without creating or overwriting files.",
    )
    args = parser.parse_args(argv)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    previous_level = _logger.level
    _logger.setLevel(
        logging.DEBUG
        if args.command == "compile-potencies" and args.verbose
        else logging.INFO
    )
    _logger.addHandler(handler)
    try:
        if args.command == "compile-potencies":
            compile_potencies()
        elif args.command == "create-new-patch":
            create_new_patch(args.new_patch, args.reference_patch, dry_run=args.dry_run)
        else:
            raise ValueError(f"Unknown command: {args.command}")
    finally:
        _logger.removeHandler(handler)
        _logger.setLevel(previous_level)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
