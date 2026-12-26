"""Test discovery and command-line options for the repository suite."""

from pytest import Parser

# Local exploratory tests are ignored by Git and are run separately.
collect_ignore = ["tests/devtools"]


def pytest_addoption(parser: Parser) -> None:
    """Make the browser switch available when collecting from the repository root."""
    parser.addoption(
        "--run-browser", action="store_true", help="run Playwright browser tests"
    )
