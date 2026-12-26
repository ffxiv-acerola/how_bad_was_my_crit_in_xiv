"""Tests for database and blob-store setup operations."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from crit_app.db import setup
from crit_app.db.schema import CREATE_TABLE_STATEMENTS


def test_initialize_database_creates_tables_and_blob_directories(
    tmp_path: Path,
) -> None:
    """Initialization creates all schema tables and expected blob directories."""
    db_uri = tmp_path / "data" / "reports.db"
    blob_uri = tmp_path / "blobs"

    setup.initialize_database(db_uri, blob_uri)

    with closing(sqlite3.connect(db_uri)) as connection:
        tables = {row[0] for row in connection.execute("select name from sqlite_master where type = 'table'")}

    assert len(tables) == len(CREATE_TABLE_STATEMENTS)
    assert {"encounter", "report", "party_report"} <= tables
    assert (blob_uri / "job-rotation-clippings").is_dir()
    assert (blob_uri / "party-analyses").is_dir()
    assert (blob_uri / "error-logs").is_dir()


def test_initialize_database_is_idempotent(tmp_path: Path) -> None:
    """Repeated schema creation completes without duplicating tables."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"

    setup.initialize_database(db_uri, blob_uri)
    setup.initialize_database(db_uri, blob_uri)

    with closing(sqlite3.connect(db_uri)) as connection:
        table_count = connection.execute("select count(*) from sqlite_master where type = 'table'").fetchone()[0]

    assert table_count == len(CREATE_TABLE_STATEMENTS)


def test_create_preserves_data_and_restores_blob_directories(tmp_path: Path) -> None:
    """Reinitializing keeps saved records and recreates missing blob directories."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    setup.initialize_database(db_uri, blob_uri)
    with closing(sqlite3.connect(db_uri)) as connection:
        connection.execute("INSERT INTO access VALUES ('analysis', 'today')")
        connection.commit()
    (blob_uri / "party-analyses").rmdir()
    setup.initialize_database(db_uri, blob_uri)
    with closing(sqlite3.connect(db_uri)) as connection:
        assert connection.execute("SELECT * FROM access").fetchall() == [("analysis", "today")]
    assert (blob_uri / "party-analyses").is_dir()


def test_main_creates_a_missing_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The setup command initializes the database and blobs when neither exists."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob_uri)

    exit_code = setup.main([])

    assert exit_code == 0
    assert db_uri.is_file()
    assert (blob_uri / "error-logs").is_dir()


def test_main_rejects_incompatible_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An incompatible database is rejected without changing its contents."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    blob_uri.mkdir()
    existing_blob = blob_uri / "cached-analysis.pkl"
    existing_blob.write_text("keep this")
    with closing(sqlite3.connect(db_uri)) as connection:
        _ = connection.execute("create table prior_data (value text)")
        connection.commit()
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob_uri)

    exit_code = setup.main([])

    assert exit_code == 1
    assert existing_blob.read_text() == "keep this"
    with closing(sqlite3.connect(db_uri)) as connection:
        assert connection.execute("select name from sqlite_master where name = 'prior_data'").fetchone() == (
            "prior_data",
        )
        assert connection.execute("select name from sqlite_master where name = 'encounter'").fetchone() is None


def test_main_creates_database_when_blob_path_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An existing blob directory does not prevent database initialization."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    blob_uri.mkdir()
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob_uri)

    exit_code = setup.main([])

    assert exit_code == 0
    assert db_uri.exists()
    assert blob_uri.is_dir()


def test_verify_rejects_missing_database_without_creating_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify does not create a missing database."""
    db_uri = tmp_path / "missing.db"
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    assert setup.main(["verify"]) == 1
    assert not db_uri.exists()


def test_verify_accepts_current_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify accepts a database created from the current schema."""
    db_uri = tmp_path / "reports.db"
    setup.initialize_database(db_uri, tmp_path / "blobs")
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    assert setup.main(["verify"]) == 0


def test_verify_rejects_schema_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing migration prevents both verification and initialization."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    setup.initialize_database(db_uri, blob_uri)
    with closing(sqlite3.connect(db_uri)) as connection:
        connection.execute("ALTER TABLE report DROP COLUMN job_build_index")
        connection.commit()
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob_uri)
    assert setup.main(["verify"]) == 1
    assert setup.main(["create"]) == 1
    with closing(sqlite3.connect(db_uri)) as connection:
        assert "job_build_index" not in {row[1] for row in connection.execute("PRAGMA table_info(report)")}


def test_create_reports_directory_write_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A storage write failure prevents startup."""
    monkeypatch.setattr(setup, "DB_URI", tmp_path / "reports.db")
    monkeypatch.setattr(setup, "BLOB_URI", tmp_path / "blobs")

    def deny_write(directory: Path) -> None:
        """Simulate a directory that cannot be written."""
        raise PermissionError(f"Cannot write {directory}")

    monkeypatch.setattr(setup, "_check_writable_directory", deny_write)
    assert setup.main(["create"]) == 1


def test_delete_setup_removes_database_sidecars_and_blobs(tmp_path: Path) -> None:
    """Delete removes the SQLite files and the entire blob directory."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    database_files = (
        db_uri,
        Path(f"{db_uri}-journal"),
        Path(f"{db_uri}-wal"),
        Path(f"{db_uri}-shm"),
    )
    for path in database_files:
        path.write_text("database file")
    blob_file = blob_uri / "cached-analysis.pkl"
    blob_file.parent.mkdir()
    blob_file.write_text("blob")

    setup.delete_setup(db_uri, blob_uri)

    assert not db_uri.exists()
    assert all(not path.exists() for path in database_files)
    assert not blob_uri.exists()


def test_main_deletes_setup_after_confirmation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The delete command removes assets after an explicit terminal confirmation."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    db_uri.write_text("database")
    blob_uri.mkdir()
    (blob_uri / "cached-analysis.pkl").write_text("blob")
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob_uri)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "DELETE")

    exit_code = setup.main(["--delete"])

    assert exit_code == 0
    assert not db_uri.exists()
    assert not blob_uri.exists()


@pytest.mark.parametrize(
    "response",
    ["", "yes", "delete", "DELETE "],
    ids=["empty", "yes", "lowercase", "extra-space"],
)
def test_main_preserves_setup_without_exact_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response: str
) -> None:
    """An incorrect confirmation leaves the database, sidecars, and blobs intact."""
    db_uri = tmp_path / "reports.db"
    sidecar = Path(f"{db_uri}-wal")
    blob = tmp_path / "blobs" / "cached-analysis.pkl"
    db_uri.write_text("database")
    sidecar.write_text("sidecar")
    blob.parent.mkdir()
    blob.write_text("blob")
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob.parent)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: response)

    assert setup.main(["--delete"]) != 0
    assert db_uri.read_text() == "database"
    assert sidecar.read_text() == "sidecar"
    assert blob.read_text() == "blob"


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt], ids=["eof", "interrupt"])
def test_main_preserves_setup_when_confirmation_is_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[BaseException]
) -> None:
    """An interrupted confirmation leaves the assets intact."""
    db_uri = tmp_path / "reports.db"
    db_uri.write_text("database")
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", tmp_path / "blobs")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)

    def interrupt(_: str) -> str:
        raise error()

    monkeypatch.setattr("builtins.input", interrupt)

    assert setup.main(["--delete"]) != 0
    assert db_uri.read_text() == "database"


def test_main_rejects_noninteractive_deletion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Piped or unavailable input cannot approve deletion."""
    db_uri = tmp_path / "reports.db"
    db_uri.write_text("database")
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", tmp_path / "blobs")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("Must not prompt on non-interactive input"))

    assert setup.main(["--delete"]) != 0
    assert db_uri.read_text() == "database"


def test_main_shows_deletion_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The confirmation identifies the database, sidecars, and blob directory."""
    db_uri = tmp_path / "reports.db"
    blob_uri = tmp_path / "blobs"
    monkeypatch.setattr(setup, "DB_URI", db_uri)
    monkeypatch.setattr(setup, "BLOB_URI", blob_uri)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "")

    assert setup.main(["--delete"]) != 0
    output = capsys.readouterr().out
    assert str(db_uri) in output
    assert str(blob_uri) in output
    assert "sidecar" in output.lower()
