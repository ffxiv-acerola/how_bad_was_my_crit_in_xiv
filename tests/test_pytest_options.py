"""Regression tests for test-suite option registration."""

import subprocess
import sys
from pathlib import Path


def test_suite_options_are_available_from_repository_root():
    """Expose the browser flag even when pytest is invoked without a test path."""
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--help"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--run-browser" in result.stdout


def test_v2_collection_does_not_require_selecting_e2e_directory():
    """Collect the full v2 tree without selecting nested conftests explicitly."""
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/crit_app_v2"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
