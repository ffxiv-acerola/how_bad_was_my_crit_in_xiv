"""Tests for compiling potency files and creating new patches through the CLI."""

import argparse
from pathlib import Path

import pandas as pd
import pytest

from crit_app_v2.game_data import Patch
from fflogs_rotation.job_data.potencies import potency


@pytest.fixture
def potency_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create an isolated potency tree in the expected working directory."""
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "fflogs_rotation/job_data/potencies/melee/Ninja"
    directory.mkdir(parents=True)
    return directory


def test_compile_command_writes_sorted_output_and_archives_existing(
    potency_tree: Path,
) -> None:
    """Compile source rows with patch validity bounds and preserve the old output."""
    header = "job,ability_id,ability_name,buff_id,base_potency\n"
    (potency_tree / "7_45-Ninja.csv").write_text(header + "Ninja,2,Second,,200\n", encoding="utf-8")
    (potency_tree / "7_4-Ninja.csv").write_text(header + "Ninja,1,First,,100\n", encoding="utf-8")
    output = potency_tree.parents[2] / "potencies.csv"
    output.write_text("old data\n", encoding="utf-8")

    assert potency.main(["compile-potencies"]) == 0

    result = pd.read_csv(output)
    assert result["ability_id"].tolist() == [1, 2]
    assert result["valid_start"].tolist() == [7.4, 7.45]
    assert result["valid_end"].tolist() == [7.41, 7.5]
    assert [p.read_text(encoding="utf-8") for p in output.parent.glob("*-potencies.csv")] == ["old data\n"]


def test_new_patch_dry_run_does_not_create_or_overwrite(potency_tree: Path) -> None:
    """Dry runs leave both missing and existing destination files untouched."""
    (potency_tree / "7_4-Ninja.csv").write_text("source", encoding="utf-8")
    other = potency_tree.parent / "Samurai"
    other.mkdir()
    (other / "7_4-Samurai.csv").write_text("source", encoding="utf-8")
    destination = other / "7_5-Samurai.csv"
    destination.write_text("existing", encoding="utf-8")

    assert potency.main(["create-new-patch", "7_5", "7_4", "--dry-run"]) == 0

    assert not (potency_tree / "7_5-Ninja.csv").exists()
    assert destination.read_text(encoding="utf-8") == "existing"


def test_new_patch_matches_exact_reference(potency_tree: Path) -> None:
    """Copy the specified patch rather than a longer patch sharing its prefix."""
    (potency_tree / "7_4-Ninja.csv").write_text("correct", encoding="utf-8")
    (potency_tree / "7_45-Ninja.csv").write_text("wrong", encoding="utf-8")

    assert potency.main(["create-new-patch", "7_5", "7_4"]) == 0

    assert (potency_tree / "7_5-Ninja.csv").read_text(encoding="utf-8") == "correct"


def test_cli_requires_patch_arguments() -> None:
    """Reject the new-patch command when required arguments are missing."""
    with pytest.raises(SystemExit) as error:
        potency.main(["create-new-patch", "7_5"])
    assert error.value.code == 2


def test_unknown_command_is_not_dispatched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject an unexpected parsed command instead of creating a patch."""
    monkeypatch.setattr(
        argparse.ArgumentParser,
        "parse_args",
        lambda *_args, **_kwargs: argparse.Namespace(command="unexpected"),
    )
    with pytest.raises(ValueError, match="unexpected"):
        potency.main([])


def test_missing_reference_patch_fails(potency_tree: Path) -> None:
    """Report a nonexistent reference patch instead of silently doing nothing."""
    with pytest.raises(FileNotFoundError, match="7_4"):
        potency.main(["create-new-patch", "7_5", "7_4"])


def test_empty_compilation_preserves_existing_output(potency_tree: Path) -> None:
    """Fail before archiving the existing output if no source CSVs are available."""
    output = potency_tree.parents[2] / "potencies.csv"
    output.write_text("old data\n", encoding="utf-8")
    with pytest.raises(ValueError):
        potency.main(["compile-potencies"])
    assert output.read_text(encoding="utf-8") == "old data\n"


@pytest.mark.parametrize(
    ("new_patch", "reference_patch"),
    [("7_5", "7_4"), ("7.5", "7.4")],
    ids=["underscore", "enum-value"],
)
def test_cli_accepts_defined_patch_formats(potency_tree: Path, new_patch: str, reference_patch: str) -> None:
    """Accept defined patches in filename and canonical enum formats."""
    (potency_tree / "7_4-Ninja.csv").write_text("source", encoding="utf-8")
    assert potency.main(["create-new-patch", new_patch, reference_patch]) == 0
    assert (potency_tree / "7_5-Ninja.csv").read_text(encoding="utf-8") == "source"


@pytest.mark.parametrize(
    ("new_patch", "reference_patch"),
    [("9_99", "7_4"), ("7_5", "9_99")],
    ids=["undefined-new", "undefined-reference"],
)
def test_cli_rejects_undefined_patches(
    potency_tree: Path, new_patch: str, reference_patch: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject either undefined patch before creating any files."""
    (potency_tree / "7_4-Ninja.csv").write_text("source", encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        potency.main(["create-new-patch", new_patch, reference_patch])
    assert error.value.code == 2
    assert "9_99" in capsys.readouterr().err
    assert not (potency_tree / "7_5-Ninja.csv").exists()
    assert not (potency_tree / "9_99-Ninja.csv").exists()


def test_create_new_patch_accepts_patch_enum(potency_tree: Path) -> None:
    """Use canonical Patch members when invoking the function directly."""
    (potency_tree / "7_4-Ninja.csv").write_text("source", encoding="utf-8")
    potency.create_new_patch(Patch.P7_5, Patch.P7_4)
    assert (potency_tree / "7_5-Ninja.csv").read_text(encoding="utf-8") == "source"


@pytest.mark.parametrize("verbose", [False, True], ids=["standard", "verbose"])
def test_compile_logging(potency_tree: Path, capsys: pytest.CaptureFixture[str], verbose: bool) -> None:
    """Log the archive in both modes and source paths only in verbose mode."""
    header = "job,ability_id,ability_name,buff_id,base_potency\n"
    sources = [potency_tree / "7_4-Ninja.csv", potency_tree / "7_45-Ninja.csv"]
    for source in sources:
        source.write_text(header + "Ninja,1,Attack,,100\n", encoding="utf-8")
    output = potency_tree.parents[2] / "potencies.csv"
    output.write_text("old data\n", encoding="utf-8")

    args = ["compile-potencies"]
    if verbose:
        args.append("--verbose")
    assert potency.main(args) == 0

    logged = capsys.readouterr().err
    archive = next(output.parent.glob("*-potencies.csv"))
    assert str(archive.relative_to(Path.cwd())) in logged
    for source in sources:
        assert (str(source.relative_to(Path.cwd())) in logged) is verbose


def test_patch_logging_is_isolated_and_not_duplicated(
    potency_tree: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Log the patch pair once per call without sending records to root loggers."""
    (potency_tree / "7_4-Ninja.csv").write_text("source", encoding="utf-8")
    for _ in range(2):
        assert potency.main(["create-new-patch", "7_5", "7_4", "--dry-run"]) == 0

    logged = capsys.readouterr().err
    assert logged.count("7_4 -> 7_5") == 2
    assert not [record for record in caplog.records if "7_4 -> 7_5" in record.message]
