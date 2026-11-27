"""Tests for provider dispatch and exception normalization."""

import pytest
import requests
from pydantic import UUID4, AnyHttpUrl, TypeAdapter, ValidationError

from crit_app_v2.build_providers import (
    BuildErrorCategory,
    BuildProvider,
    BuildProviderError,
    BuildUrl,
)
from crit_app_v2.build_providers.build_dispatch import (
    load_job_build,
    validate_job_build_url,
)
from crit_app_v2.build_providers.models import EtroBuildResponse


def _build_url(provider: BuildProvider = BuildProvider.XIV_GEAR) -> BuildUrl:
    host = "etro.gg/gearset/11111111-1111-4111-8111-111111111111"
    if provider is BuildProvider.XIV_GEAR:
        host = "xivgear.app/?page=bis%7Csch%7Cendwalker%7Canabaseios"
    return BuildUrl(build_url=AnyHttpUrl(f"https://{host}"))


def test_validate_job_build_url_normalizes_invalid_input():
    """Normalize unsupported URLs as invalid input."""
    with pytest.raises(BuildProviderError) as error:
        validate_job_build_url("https://example.com/build")

    assert error.value.category is BuildErrorCategory.INVALID_URL
    assert error.value.provider is None


@pytest.mark.parametrize(
    ("status_code", "category"),
    [
        (400, BuildErrorCategory.REJECTED),
        (404, BuildErrorCategory.REJECTED),
        (408, BuildErrorCategory.PROVIDER_UNAVAILABLE),
        (429, BuildErrorCategory.PROVIDER_UNAVAILABLE),
        (500, BuildErrorCategory.PROVIDER_UNAVAILABLE),
    ],
    ids=[
        "400-rejected",
        "404-rejected",
        "408-unavailable",
        "429-unavailable",
        "500-unavailable",
    ],
)
def test_http_status_is_normalized(monkeypatch, status_code, category):
    """Map HTTP status codes to provider error categories."""
    response = requests.Response()
    response.status_code = status_code

    def fail_load(_url):
        raise requests.HTTPError(response=response)

    monkeypatch.setattr(
        "crit_app_v2.build_providers.build_dispatch._load_provider_build",
        fail_load,
    )

    with pytest.raises(BuildProviderError) as error:
        load_job_build(_build_url())

    assert error.value.category is category
    assert error.value.status_code == status_code
    assert error.value.provider is BuildProvider.XIV_GEAR


@pytest.mark.parametrize(
    ("exception", "category"),
    [
        (requests.Timeout("timeout"), BuildErrorCategory.PROVIDER_UNAVAILABLE),
        (requests.ConnectionError("network"), BuildErrorCategory.PROVIDER_UNAVAILABLE),
        (KeyError("response field"), BuildErrorCategory.UNEXPECTED_RESPONSE),
    ],
    ids=["timeout", "network-error", "unexpected-response"],
)
def test_provider_exceptions_are_normalized(monkeypatch, exception, category):
    """Map provider exceptions to stable error categories."""

    def fail_load(_url):
        raise exception

    monkeypatch.setattr(
        "crit_app_v2.build_providers.build_dispatch._load_provider_build",
        fail_load,
    )

    with pytest.raises(BuildProviderError) as error:
        load_job_build(_build_url())

    assert error.value.category is category


def _patch_loader(monkeypatch, exception):
    """Make the provider loader raise ``exception``."""

    def fail_load(_url):
        raise exception

    monkeypatch.setattr("crit_app_v2.build_providers.build_dispatch._load_provider_build", fail_load)


def _uuid_validation_error() -> ValidationError:
    """Create the validation error Pydantic raises for a malformed UUID."""
    with pytest.raises(ValidationError) as error:
        TypeAdapter(UUID4).validate_python("not-a-uuid")
    return error.value


def _response_validation_error() -> ValidationError:
    """Create a validation error for a structurally invalid Etro response."""
    with pytest.raises(ValidationError) as error:
        EtroBuildResponse.model_validate({})
    return error.value


@pytest.mark.parametrize(
    ("exception", "category"),
    [
        (requests.exceptions.JSONDecodeError("bad json", "doc", 0), BuildErrorCategory.UNEXPECTED_RESPONSE),
        (_uuid_validation_error(), BuildErrorCategory.REJECTED),
        (_response_validation_error(), BuildErrorCategory.UNEXPECTED_RESPONSE),
        (requests.HTTPError("no response"), BuildErrorCategory.PROVIDER_UNAVAILABLE),
    ],
    ids=["invalid-json", "bad-uuid", "invalid-response", "http-error-without-response"],
)
def test_more_provider_exceptions_are_normalized(monkeypatch, exception, category):
    """Map JSON, validation, and response-less HTTP failures to stable categories."""
    _patch_loader(monkeypatch, exception)

    with pytest.raises(BuildProviderError) as error:
        load_job_build(_build_url())

    assert error.value.category is category


def test_unexpected_failures_are_logged_but_not_exposed(monkeypatch, caplog):
    """Log an unforeseen exception while exposing only a generic category."""
    _patch_loader(monkeypatch, KeyError("secret detail"))

    with pytest.raises(BuildProviderError) as error:
        load_job_build(_build_url())

    assert "secret detail" not in str(error.value)
    assert "Unexpected error while loading" in caplog.text


@pytest.mark.parametrize(
    ("provider", "loader"),
    [(BuildProvider.ETRO, "load_etro_build"), (BuildProvider.XIV_GEAR, "load_xiv_gear_build")],
    ids=["etro", "xivgear"],
)
def test_loading_routes_to_the_matching_provider(monkeypatch, provider, loader):
    """Send each URL to its own provider loader."""
    sentinel = object()
    monkeypatch.setattr(f"crit_app_v2.build_providers.build_dispatch.{loader}", lambda _url: sentinel)

    assert load_job_build(_build_url(provider)) is sentinel


def test_unsupported_provider_is_rejected():
    """Reject a URL classified as a provider with no external loader."""

    class Internal:
        build_provider = BuildProvider.INTERNAL

    with pytest.raises(BuildProviderError) as error:
        load_job_build(Internal())  # type: ignore[arg-type]

    assert error.value.category is BuildErrorCategory.REJECTED


def test_validate_job_build_url_rejects_non_url_text():
    """Treat text that is not a URL as invalid input."""
    with pytest.raises(BuildProviderError) as error:
        validate_job_build_url("not a url")

    assert error.value.category is BuildErrorCategory.INVALID_URL
