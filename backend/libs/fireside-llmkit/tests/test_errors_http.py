"""Provider failures and the HTTP helpers that classify error responses and transport failures, all offline."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import httpx2
import pytest
from fireside_kernel.redaction import MASK, Redactor
from fireside_llmkit.errors import ProviderFailure, ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_llmkit.http import (
    error_message,
    guarded,
    make_client,
    parse_retry_after,
    raise_for_status,
    transport_failure,
)

SECRET = "sk-llmkit-test-secret-0123456789"


def test_failure_messages_are_redacted_cut_and_prefixed_with_the_provider():
    Redactor.register(SECRET)
    failure = ProviderTransient("acme", f"key {SECRET} rejected " + "x" * 600, status=503, retry_after_s=2.0)
    assert SECRET not in failure.message and MASK in failure.message and len(failure.message) == 500
    assert str(failure) == f"acme: {failure.message}"
    assert (failure.provider, failure.status, failure.retry_after_s, failure.kind) == ("acme", 503, 2.0, "http")
    assert str(ProviderFailure("acme")) == "acme"


def test_failure_kinds_and_reasons():
    assert issubclass(ProviderTransient, ProviderFailure) and issubclass(ProviderRejected, ProviderFailure)
    assert issubclass(ProviderUnavailable, ProviderFailure)
    assert ProviderTransient("acme", kind="timeout").retry_after_s is None
    assert ProviderRejected("acme", "bad request", status=400).reason == "request"
    unavailable = ProviderUnavailable("acme", "missing api key", reason="missing_key")
    assert (unavailable.reason, unavailable.status, unavailable.message) == ("missing_key", None, "missing api key")


@pytest.mark.parametrize("status", [200, 201, 204])
def test_success_passes(status):
    raise_for_status(httpx.Response(status), "acme")


@pytest.mark.parametrize("status", [408, 409, 425, 429, 500, 502, 503, 529])
def test_throttling_and_server_errors_are_transient(status):
    resp = httpx.Response(status, json={"error": {"message": "slow down", "type": "rate_limit"}})
    with pytest.raises(ProviderTransient) as caught:
        raise_for_status(resp, "acme")
    failure = caught.value
    assert (failure.provider, failure.status, failure.kind, failure.message) == ("acme", status, "http", "slow down")
    assert failure.retry_after_s is None


def test_transient_failures_carry_retry_after():
    with pytest.raises(ProviderTransient) as caught:
        raise_for_status(httpx.Response(429, headers={"retry-after": "7"}, json={}), "acme")
    assert caught.value.retry_after_s == 7.0


@pytest.mark.parametrize(
    ("status", "message", "reason"),
    [
        (400, "Invalid model name", "request"),
        (404, "No such model", "request"),
        (401, "Invalid API key", "auth"),
        (403, "Forbidden for this project", "auth"),
        (400, "Output blocked by the content_filter", "content_policy"),
        (400, "Request rejected by moderation", "content_policy"),
        (403, "Prompt violates our Safety policy", "content_policy"),
    ],
)
def test_client_errors_are_rejections_with_a_reason(status, message, reason):
    with pytest.raises(ProviderRejected) as caught:
        raise_for_status(httpx.Response(status, json={"error": {"message": message}}), "acme")
    assert (caught.value.status, caught.value.reason, caught.value.message) == (status, reason, message)


@pytest.mark.parametrize(
    ("resp", "expected"),
    [
        (httpx.Response(400, json={"error": {"message": "Bad field", "type": "invalid_request"}}), "Bad field"),
        (httpx.Response(529, json={"error": {"type": "overloaded_error"}}), "overloaded_error"),
        (httpx.Response(400, json={"error": "plain error"}), "plain error"),
        (httpx.Response(404, json={"error": None, "detail": "Not here"}), "Not here"),
        (httpx.Response(404, json={"detail": "Not here"}), "Not here"),
        (httpx.Response(400, json={"message": "Bad model"}), "Bad model"),
        (httpx.Response(529, json={"type": "overloaded"}), "overloaded"),
        (
            httpx.Response(
                401,
                json={"detail": {"error_type": "authentication_error", "message": "Check your API key."}},
            ),
            "Check your API key.",
        ),
        (httpx.Response(429, json={"detail": {"error_type": "rate_limit_error"}}), "rate_limit_error"),
        (
            httpx.Response(422, json={"detail": [{"loc": ["body", "model"], "msg": "Field required"}, {"x": 1}]}),
            "Field required",
        ),
        (httpx.Response(500, json=["unexpected", "shape"]), "['unexpected', 'shape']"),
        (httpx.Response(502, text="<html>" + "b" * 400), "<html>" + "b" * 294),
    ],
)
def test_error_message_reads_common_error_bodies(resp, expected):
    assert error_message(resp) == expected


def test_retry_after_accepts_seconds_and_http_dates():
    assert parse_retry_after(None) is None
    assert parse_retry_after("") is None
    assert parse_retry_after(" 7 ") == 7.0
    assert parse_retry_after("1.5") == 1.5
    assert parse_retry_after("-3") == 0.0
    assert parse_retry_after("soon") is None
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    assert 50 < (parse_retry_after(later) or 0) <= 60
    earlier = format_datetime(datetime.now(UTC) - timedelta(seconds=60), usegmt=True)
    assert parse_retry_after(earlier) == 0.0


def test_guarded_returns_the_result():
    assert guarded("acme", lambda: 42) == 42


def raising(exc: BaseException):
    def call():
        raise exc

    return call


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (httpx.ReadTimeout("read timed out"), "timeout"),
        (httpx.ConnectTimeout("connect timed out"), "timeout"),
        (httpx.ConnectError("connection refused"), "unreachable"),
        (httpx.RemoteProtocolError("peer closed connection"), "unreachable"),
        (httpx.ReadError("connection reset"), "unreachable"),
    ],
)
def test_transport_failures_are_transient(exc, kind):
    with pytest.raises(ProviderTransient) as caught:
        guarded("acme", raising(exc))
    assert (caught.value.kind, caught.value.message) == (kind, kind) and caught.value.__cause__ is exc


@pytest.mark.parametrize("exc", [httpx.UnsupportedProtocol("ftp is not supported"), httpx.TooManyRedirects("loop")])
def test_other_http_errors_mean_the_provider_is_unavailable(exc):
    with pytest.raises(ProviderUnavailable) as caught:
        guarded("acme", raising(exc))
    assert caught.value.reason == "unreachable" and caught.value.message == str(exc)


@pytest.mark.parametrize(
    ("exc", "expected", "message"),
    [
        (httpx2.ReadTimeout("slow"), ProviderTransient, "timeout"),
        (httpx2.ConnectError("refused"), ProviderTransient, "unreachable"),
        (httpx2.RemoteProtocolError("closed"), ProviderTransient, "unreachable"),
        (httpx2.ReadError("reset"), ProviderTransient, "unreachable"),
        (httpx2.WriteError("reset"), ProviderTransient, "unreachable"),
        (httpx2.UnsupportedProtocol("unsupported"), ProviderUnavailable, "unsupported"),
    ],
)
def test_pooled_http_errors_keep_the_same_failure_classification(exc, expected, message):
    failure = transport_failure("acme", exc)
    assert isinstance(failure, expected) and failure.message == message


def test_guarded_leaves_other_exceptions_alone():
    with pytest.raises(KeyError):
        guarded("acme", raising(KeyError("model")))


def test_client_resolves_paths_against_the_base_url_and_sends_its_headers():
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"data": []})

    transport = httpx.MockTransport(handle)
    with make_client("https://api.acme.example/v1/", timeout_s=12, transport=transport, headers={"x-key": "k"}) as c:
        assert c.timeout.read == 12
        raise_for_status(guarded("acme", lambda: c.get("models")), "acme")
    assert str(seen[0].url) == "https://api.acme.example/v1/models" and seen[0].headers["x-key"] == "k"
