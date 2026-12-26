"""Initialize or delete the v2 application database and blob store."""

import argparse
import logging
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from crit_app.config import BLOB_URI, DB_URI
from crit_app.db.connection import get_connection
from crit_app.db.schema import create_tables
from crit_app.logging_config import configure_logging

_BLOB_SUBDIRECTORIES = (
    "job-rotation-clippings",
    "party-analyses",
    "error-logs",
)
logger = logging.getLogger(__name__)


class SetupError(Exception):
    """Report an incompatible or inaccessible application data store."""


def _schema(connection: sqlite3.Connection) -> dict[str, tuple[object, ...]]:
    """Describe application tables without depending on SQL formatting or column order."""
    tables: dict[str, tuple[object, ...]] = {}
    for _, name, kind, _, _, strict in connection.execute("PRAGMA table_list"):
        if kind != "table" or name.startswith("sqlite_"):
            continue
        columns = tuple(
            sorted(
                tuple(row[1:])
                for row in connection.execute(
                    "SELECT * FROM pragma_table_xinfo(?)", (name,)
                )
            )
        )
        foreign_keys = tuple(
            sorted(
                tuple(row[2:])
                for row in connection.execute(
                    "SELECT * FROM pragma_foreign_key_list(?)", (name,)
                )
            )
        )
        indexes = []
        for _, index_name, unique, origin, partial in connection.execute(
            "SELECT * FROM pragma_index_list(?)", (name,)
        ):
            if unique:
                fields = tuple(
                    tuple(row[2:])
                    for row in connection.execute(
                        "SELECT * FROM pragma_index_xinfo(?)", (index_name,)
                    )
                )
                indexes.append((origin, partial, fields))
        tables[name] = (strict, columns, foreign_keys, tuple(sorted(indexes)))
    return tables


def verify_database(db_uri: Path = DB_URI) -> None:
    """Verify an existing database matches the current application schema.

    Raises
    ------
    SetupError
        If the database is missing, unreadable, or has an incompatible schema.
    """
    try:
        with closing(sqlite3.connect(":memory:")) as expected:
            create_tables(expected)
            expected_schema = _schema(expected)
        with closing(
            sqlite3.connect(f"{db_uri.resolve().as_uri()}?mode=rw", uri=True)
        ) as actual:
            actual_schema = _schema(actual)
        for name, definition in expected_schema.items():
            if actual_schema.get(name) != definition:
                raise SetupError(
                    f"Incompatible database schema for table {name}; perform the manual migration."
                )
    except sqlite3.Error as error:
        raise SetupError(f"Cannot read database {db_uri}: {error}") from error


def _check_writable_directory(directory: Path) -> None:
    """Check that the current process can create a temporary file in a directory."""
    with tempfile.TemporaryFile(dir=directory):
        pass


def create_blob_directories(blob_uri: Path = BLOB_URI) -> None:
    """Create the blob root and its application subdirectories.

    Parameters
    ----------
    blob_uri : pathlib.Path
        Root path for cached analysis files.
    """
    blob_uri.mkdir(parents=True, exist_ok=True)
    for subdirectory in _BLOB_SUBDIRECTORIES:
        (blob_uri / subdirectory).mkdir(parents=True, exist_ok=True)


def initialize_database(
    db_uri: Path = DB_URI,
    blob_uri: Path = BLOB_URI,
) -> None:
    """Create or verify the database and prepare writable blob directories.

    Parameters
    ----------
    db_uri : pathlib.Path
        SQLite database path.
    blob_uri : pathlib.Path
        Root path for cached analysis files.
    """
    db_uri.parent.mkdir(parents=True, exist_ok=True)
    if db_uri.exists():
        verify_database(db_uri)
    else:
        # Exclusive creation prevents treating a concurrent creator's file as ours.
        with db_uri.open("xb"):
            pass
        try:
            with get_connection(db_uri) as connection:
                _ = connection.execute("BEGIN")
                create_tables(connection)
            verify_database(db_uri)
        except Exception:
            db_uri.unlink(missing_ok=True)
            raise
    create_blob_directories(blob_uri)
    _check_writable_directory(db_uri.parent)
    for directory in (blob_uri, *(blob_uri / name for name in _BLOB_SUBDIRECTORIES)):
        _check_writable_directory(directory)


def _remove_path(path: Path) -> None:
    """Remove a file, directory tree, or symlink at the specified path."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _database_paths(db_uri: Path) -> tuple[Path, ...]:
    """Return the database path and its known SQLite sidecar paths."""
    return (
        db_uri,
        Path(f"{db_uri}-journal"),
        Path(f"{db_uri}-wal"),
        Path(f"{db_uri}-shm"),
    )


def delete_setup(
    db_uri: Path = DB_URI,
    blob_uri: Path = BLOB_URI,
) -> None:
    """Delete the database, SQLite sidecars, and all cached blob data.

    Parameters
    ----------
    db_uri : pathlib.Path
        SQLite database path.
    blob_uri : pathlib.Path
        Root path for cached analysis files. Its contents are deleted.
    """
    for database_path in _database_paths(db_uri):
        _remove_path(database_path)
    _remove_path(blob_uri)


def has_existing_setup(
    db_uri: Path = DB_URI,
    blob_uri: Path = BLOB_URI,
) -> bool:
    """Return whether either configured setup path already exists.

    Parameters
    ----------
    db_uri : pathlib.Path
        SQLite database path.
    blob_uri : pathlib.Path
        Root path for cached analysis files.

    Returns
    -------
    bool
        Whether the database path or blob-store path exists.
    """
    return any(path.exists() for path in _database_paths(db_uri)) or blob_uri.exists()


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for database maintenance operations."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "mode", nargs="?", choices=("create", "verify"), default="create"
    )
    _ = parser.add_argument(
        "--delete",
        action="store_true",
        help="delete the database and all blob data",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Create or verify storage, or delete it after interactive confirmation.

    Parameters
    ----------
    argv : sequence of str or None, optional
        Command-line arguments. Defaults to the process arguments.

    Returns
    -------
    int
        Process exit status, zero on success.
    """
    args = _build_parser().parse_args(argv)

    if args.delete and args.mode != "create":
        print("--delete cannot be combined with verify.", file=sys.stderr)
        return 1

    if args.delete:
        print(
            "WARNING: This permanently deletes the database, SQLite sidecars, and all blob data:"
        )
        for path in _database_paths(DB_URI):
            print(f"  {path}")
        print(f"  {BLOB_URI}")
        if not sys.stdin.isatty():
            print(
                "Deletion requires an interactive terminal; no changes made.",
                file=sys.stderr,
            )
            return 1
        try:
            confirmation = input("Type DELETE to confirm: ")
        except (EOFError, KeyboardInterrupt):
            print("\nDeletion cancelled; no changes made.", file=sys.stderr)
            return 1
        if confirmation != "DELETE":
            print("Deletion cancelled; no changes made.", file=sys.stderr)
            return 1
        delete_setup(DB_URI, BLOB_URI)
        print("Database and blob data deleted.")
        return 0

    try:
        if args.mode == "verify":
            verify_database(DB_URI)
            _check_writable_directory(DB_URI.parent)
            logger.info("Database schema verified: %s", DB_URI)
        else:
            initialize_database(DB_URI, BLOB_URI)
            logger.info("Database schema and blob directories are ready")
    except (SetupError, OSError, sqlite3.Error) as error:
        logger.error("Storage setup failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    configure_logging()
    raise SystemExit(main())
