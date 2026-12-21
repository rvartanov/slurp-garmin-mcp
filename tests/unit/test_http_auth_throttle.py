"""Wrong HTTP credentials are counted per client, logged and answered with 429."""

import asyncio
import logging

import pytest

from garmin_mcp.http_auth import BearerTokenGate, FailedAuthLimiter, UrlSecretGate

TOKEN = "s3cret-token"
SECRET = "c0ffee-url-secret-0123456789abcdef"
WRONG = "guess-guess-guess-guess"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


async def _ok_app(_scope, _receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _request(gate, path="/mcp", token=None, client="203.0.113.7"):
    """Send one request; return (status, headers)."""
    headers = [] if token is None else [(b"authorization", f"Bearer {token}".encode())]
    scope = {
        "type": "http", "method": "POST", "path": path, "headers": headers,
        "client": (client, 1234) if client else None,
    }
    sent = []

    async def send(message):
        sent.append(message)

    asyncio.run(gate(scope, None, send))
    return sent[0]["status"], {k.decode(): v.decode() for k, v in sent[0]["headers"]}


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def limiter(clock):
    return FailedAuthLimiter(clock)


@pytest.fixture
def lines(limiter):
    """Log lines of the limiter, formatted as they reach stderr."""
    records = []

    class Collect(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = Collect()
    logger = logging.getLogger("garmin_mcp.http_auth")
    logger.addHandler(handler)
    yield records
    logger.removeHandler(handler)


def test_wrong_token_is_throttled_until_the_window_ends(limiter, clock):
    gate = BearerTokenGate(_ok_app, TOKEN, limiter)
    for _ in range(limiter.MAX_FAILURES):
        assert _request(gate, token="wrong")[0] == 401

    clock.now += 100
    status, headers = _request(gate, token="wrong")
    assert status == 429
    assert headers["retry-after"] == str(limiter.WINDOW_SECONDS - 100)
    assert _request(gate, token="wrong", client="203.0.113.8")[0] == 401

    clock.now += limiter.WINDOW_SECONDS - 100
    assert _request(gate, token="wrong")[0] == 401


def test_right_credential_works_from_a_throttled_address(limiter):
    bearer = BearerTokenGate(_ok_app, TOKEN, limiter)
    url = UrlSecretGate(_ok_app, SECRET, limiter)
    for _ in range(limiter.MAX_FAILURES + 5):
        _request(bearer, token="wrong")

    assert _request(bearer, token="wrong")[0] == 429
    assert _request(bearer, token=TOKEN)[0] == 200
    assert _request(url, path=f"/{SECRET}/mcp")[0] == 200


def test_wrong_url_secret_is_throttled(limiter):
    gate = UrlSecretGate(_ok_app, SECRET, limiter)
    for _ in range(limiter.MAX_FAILURES):
        assert _request(gate, path=f"/{WRONG}/mcp")[0] == 404
    assert _request(gate, path=f"/{WRONG}/mcp")[0] == 429


def test_requests_without_a_credential_never_count(limiter, lines):
    bearer = BearerTokenGate(_ok_app, TOKEN, limiter)
    url = UrlSecretGate(_ok_app, SECRET, limiter)
    for _ in range(limiter.MAX_FAILURES + 5):
        assert _request(bearer)[0] == 401
        for path in ("/", "/mcp", "/favicon.ico", "/.well-known/oauth-protected-resource", f"/{SECRET}"):
            assert _request(url, path=path)[0] == 404
    assert lines == []


def test_ipv6_clients_are_counted_per_64(limiter):
    gate = BearerTokenGate(_ok_app, TOKEN, limiter)
    for i in range(limiter.MAX_FAILURES):
        assert _request(gate, token="wrong", client=f"2001:db8:0:1::{i + 1:x}")[0] == 401
    assert _request(gate, token="wrong", client="2001:db8:0:1:ffff::1")[0] == 429
    assert _request(gate, token="wrong", client="2001:db8:0:2::1")[0] == 401


def test_log_lines_name_the_address_and_never_the_guess(limiter, lines):
    url = UrlSecretGate(_ok_app, SECRET, limiter)
    bearer = BearerTokenGate(_ok_app, TOKEN, limiter)
    _request(url, path=f"/{WRONG}/mcp", client="::ffff:203.0.113.7")
    for _ in range(limiter.MAX_FAILURES + 20):
        _request(bearer, token=WRONG)

    assert lines[0] == "HTTP auth failed from 203.0.113.7: wrong URL secret"
    assert lines[1] == "HTTP auth failed from 203.0.113.7: wrong bearer token"
    assert lines[-1] == "HTTP auth throttled for 203.0.113.7: too many failures"
    # A guesser cannot fill the log.
    assert len(lines) == limiter.MAX_FAILURES + 1
    assert WRONG not in "\n".join(lines)


@pytest.mark.parametrize("client", [None, "testclient", "203.0.113.7\nHTTP auth failed from 198.51.100.1"])
def test_an_unusable_address_is_logged_as_unknown(limiter, lines, client):
    _request(BearerTokenGate(_ok_app, TOKEN, limiter), token="wrong", client=client)
    assert lines == ["HTTP auth failed from unknown: wrong bearer token"]


def test_memory_is_bounded(limiter, monkeypatch):
    monkeypatch.setattr(FailedAuthLimiter, "MAX_CLIENTS", 3)
    gate = BearerTokenGate(_ok_app, TOKEN, limiter)
    for i in range(10):
        _request(gate, token="wrong", client=f"198.51.100.{i}")
    assert len(limiter._failures) == 3
