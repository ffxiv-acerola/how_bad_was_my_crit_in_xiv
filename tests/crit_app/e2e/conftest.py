"""Fixtures for opt-in, isolated browser tests."""

import os
import subprocess
import sys
import time
from importlib.util import find_spec
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import pytest


def pytest_collection_modifyitems(config, items):
    """Skip browser tests unless the browser suite was explicitly requested."""
    if config.getoption("--run-browser"):
        return
    browser_dir = Path(__file__).parent
    for item in items:
        if Path(str(item.path)).parent == browser_dir:
            item.add_marker(pytest.mark.skip(reason="pass --run-browser to run browser tests"))


def pytest_configure(config):
    """Report a missing browser test dependency when the suite is requested."""
    if config.getoption("--run-browser") and find_spec("pytest_playwright") is None:
        raise pytest.UsageError("Install browser dependencies with: uv sync --group browser")


@pytest.fixture
def browser_server(tmp_path):
    """Run a fresh stubbed app with its own database and blob directory."""
    port_file = tmp_path / "port"
    log_file = tmp_path / "server.log"
    env = os.environ.copy()
    env.update(
        {
            "FFLOGS_TOKEN": "browser-test-token",
            "DB_URI": str(tmp_path / "reports.db"),
            "BLOB_URI": str(tmp_path / "blobs"),
            "DASH_CACHE_DIR": str(tmp_path / "dash-cache"),
            "DASH_DEBUG": "false",
            "PYTHON_DOTENV_DISABLED": "1",
            "BROWSER_TEST_PORT_FILE": str(port_file),
        }
    )
    script = Path(__file__).with_name("browser_server.py")
    with log_file.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-u", str(script)],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail(f"Browser test server exited:\n{log_file.read_text()}")
                if port_file.exists():
                    base_url = f"http://127.0.0.1:{port_file.read_text(encoding='utf-8')}"
                    try:
                        with urlopen(f"{base_url}/analysis", timeout=1) as response:
                            if response.status == 200:
                                break
                    except HTTPError as error:
                        pytest.fail(f"Browser test server returned {error.code}:\n{log_file.read_text()}")
                    except URLError:
                        pass
                time.sleep(0.1)
            else:
                pytest.fail(f"Browser test server did not start:\n{log_file.read_text()}")
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        server_output = log_file.read_text(encoding="utf-8")
        assert "ERROR:" not in server_output, server_output
        assert "Traceback (most recent call last):" not in server_output, server_output
