"""Tests for the shared FFLogs GraphQL client."""

from unittest.mock import Mock

import pytest
import requests

from crit_app_v2.fflogs_encounters.client import fflogs_headers, query_report
from crit_app_v2.fflogs_encounters.errors import FFLogsError, FFLogsErrorCategory


def test_fflogs_headers_use_v2_token(monkeypatch):
    """Use the v2 configured token for FFLogs authorization."""
    monkeypatch.setattr("crit_app_v2.fflogs_encounters.client.FFLOGS_TOKEN", "dummy")
    assert fflogs_headers()["Authorization"] == "Bearer dummy"


def test_query_report_returns_report_and_sends_named_operation(monkeypatch):
    """Return the common report payload and send operation metadata."""
    report_data = {"fights": [], "startTime": 123}
    response = Mock()
    response.json.return_value = {"data": {"reportData": {"report": report_data}}}
    post = Mock(return_value=response)
    monkeypatch.setattr("crit_app_v2.fflogs_encounters.client.requests.post", post)

    result = query_report(
        "query Test($code: String!) { reportData { report(code: $code) { fights { id } } } }",
        variables={"code": "report-code"},
        operation_name="Test",
    )

    assert result == report_data
    request_kwargs = post.call_args.kwargs
    assert request_kwargs["json"]["operationName"] == "Test"
    assert request_kwargs["json"]["variables"] == {"code": "report-code"}
    assert request_kwargs["headers"]["Authorization"].startswith("Bearer ")


def _raise_on_post(monkeypatch, exception):
    """Make the FFLogs HTTP request raise ``exception``."""

    def post(*_args, **_kwargs):
        raise exception

    monkeypatch.setattr("crit_app_v2.fflogs_encounters.client.requests.post", post)


def _http_error(status_code):
    """Build an HTTPError carrying a response with ``status_code``."""
    response = requests.Response()
    response.status_code = status_code
    return requests.HTTPError(response=response)


@pytest.mark.parametrize(
    ("exception", "category"),
    [
        (_http_error(400), FFLogsErrorCategory.REQUEST_REJECTED),
        (_http_error(408), FFLogsErrorCategory.FFLOGS_UNAVAILABLE),
        (_http_error(429), FFLogsErrorCategory.FFLOGS_UNAVAILABLE),
        (_http_error(503), FFLogsErrorCategory.FFLOGS_UNAVAILABLE),
        (requests.HTTPError("no response"), FFLogsErrorCategory.FFLOGS_UNAVAILABLE),
        (requests.ConnectionError("down"), FFLogsErrorCategory.FFLOGS_UNAVAILABLE),
        (requests.Timeout("slow"), FFLogsErrorCategory.FFLOGS_UNAVAILABLE),
    ],
    ids=["400", "408", "429", "503", "http-error-without-response", "connection", "timeout"],
)
def test_request_failures_are_classified(monkeypatch, exception, category):
    """Map HTTP and connection failures to stable FFLogs error categories."""
    _raise_on_post(monkeypatch, exception)

    with pytest.raises(FFLogsError) as error:
        query_report("query", variables={}, operation_name="Test")

    assert error.value.category is category
