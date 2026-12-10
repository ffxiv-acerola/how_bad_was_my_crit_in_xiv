"""Command-line option for the opt-in browser suite."""

from pytest import Parser


def pytest_addoption(parser: Parser) -> None:
    """Make the browser switch available when collecting from the repository root."""
    parser.addoption(
        "--run-browser", action="store_true", help="run Playwright browser tests"
    )
