"""Decides per HTTP request who it is, before anything else runs.

Every request to the MCP endpoint leaves here with a grant in its ASGI scope,
or gets an answer from here. Paths the server does not have are a plain 404.
"""

import logging
import re

from starlette.responses import JSONResponse

from garmin_mcp import http_auth
from garmin_mcp.access.accounts import SCOPE_KEY
from garmin_mcp.access.provider import READ_SCOPE, WRITE_SCOPE
from garmin_mcp.access.settings import AccessSettings
from garmin_mcp.access.store import SERVER_GRANT, Grant, Store

MCP_PATH = "/mcp"
RESOURCE_METADATA_PATH = "/.well-known/oauth-protected-resource"
SERVER_METADATA_PATH = "/.well-known/oauth-authorization-server"
OPEN_PATHS = frozenset(
    {
        RESOURCE_METADATA_PATH,
        RESOURCE_METADATA_PATH + MCP_PATH,
        SERVER_METADATA_PATH,
        "/authorize",
        "/token",
        "/register",
        "/revoke",
    }
)
OPEN_PREFIXES = ("/signin/", "/assets/")
# Longest secret worth looking up; ours have 43 characters.
MAX_SECRET_LENGTH = 200


def _with_grant(scope, grant: Grant, path: str | None = None):
    forwarded = dict(scope)
    forwarded[SCOPE_KEY] = grant
    if path is not None:
        forwarded["path"] = path
        forwarded["raw_path"] = path.encode("ascii")
    return forwarded


class ServerGrant:
    """Behind the shared token or URL secret: the server's own account, and
    only the MCP endpoint, as without the access layer."""

    def __init__(self, app):
        self._app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path")
            if path != MCP_PATH and path not in http_auth.UNAUTHENTICATED_PATHS:
                await _not_found(scope, receive, send)
                return
            scope = _with_grant(scope, SERVER_GRANT)
        await self._app(scope, receive, send)


async def _not_found(scope, receive, send):
    await JSONResponse({"error": "not_found"}, status_code=404)(scope, receive, send)


class AccessGate:
    def __init__(
        self,
        app,
        store: Store,
        settings: AccessSettings,
        http_token: str | None = None,
        url_secret: str | None = None,
        limiter: http_auth.FailedAuthLimiter | None = None,
    ):
        self._app = app
        self._store = store
        self._settings = settings
        self._limiter = limiter or http_auth.FailedAuthLimiter()
        self._url_secret = url_secret
        shared = ServerGrant(app)
        self._token_gate = None
        if http_token:
            self._token_gate = http_auth.BearerTokenGate(shared, http_token, self._limiter)
            shared = self._token_gate
        self._secret_gate = (
            http_auth.UrlSecretGate(shared, url_secret, self._limiter) if url_secret else None
        )

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if scope["type"] != "http":
            return
        path = scope.get("path") or ""
        if path == MCP_PATH:
            await self._mcp(scope, receive, send)
        elif (
            path in http_auth.UNAUTHENTICATED_PATHS
            or path in OPEN_PATHS
            or path.startswith(OPEN_PREFIXES)
        ):
            await self._app(scope, receive, send)
        elif path.startswith(MCP_PATH + "/"):
            await self._address(scope, receive, send, path[len(MCP_PATH) + 1 :])
        elif self._secret_gate is not None:
            await self._secret_gate(scope, receive, send)
        else:
            await _not_found(scope, receive, send)

    async def _mcp(self, scope, receive, send):
        # The shared token, unless it only counts under the URL secret.
        if (
            self._token_gate is not None
            and self._secret_gate is None
            and self._token_gate.authorized(scope)
        ):
            await self._token_gate(scope, receive, send)
            return
        credential = None
        for name, value in scope.get("headers") or ():
            if name.lower() == b"authorization":
                scheme, _, rest = value.strip().partition(b" ")
                if scheme.lower() == b"bearer":
                    credential = rest.strip().decode("latin-1")
                break
        grant = None
        if credential and len(credential) <= MAX_SECRET_LENGTH:
            grant = self._store.grant_for_token(credential, self._settings.resource)
        if grant is None:
            await self._challenge(scope, receive, send, invalid=credential is not None)
            return
        await self._app(_with_grant(scope, grant), receive, send)

    async def _challenge(self, scope, receive, send, invalid: bool):
        """401 that tells the client where to sign in.

        Never 429: a client whose token ran out must see 401 to renew it, and
        the clients of a hosted service share addresses.
        """
        parts = []
        if invalid:
            parts += ['error="invalid_token"', 'error_description="Sign in again."']
        parts += [
            f'resource_metadata="{self._settings.public_url}{RESOURCE_METADATA_PATH}{MCP_PATH}"',
            f'scope="{READ_SCOPE} {WRITE_SCOPE}"',
        ]
        await JSONResponse(
            {"error": "invalid_token" if invalid else "unauthorized"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer " + ", ".join(parts)},
        )(scope, receive, send)

    async def _address(self, scope, receive, send, secret: str):
        grant = None
        if 0 < len(secret) <= MAX_SECRET_LENGTH:
            grant = self._store.grant_for_address(secret)
        if grant is not None:
            await self._app(_with_grant(scope, grant, MCP_PATH), receive, send)
            return
        if len(secret) >= http_auth.URL_SECRET_MIN_LENGTH:
            retry_after = self._limiter.record_failure(scope, "personal address")
            if retry_after is not None:
                await http_auth._too_many_failures(retry_after)(scope, receive, send)
                return
            self._store.log("refused", "personal address")
        await _not_found(scope, receive, send)


class RedactAccessPaths(logging.Filter):
    """Keep personal addresses and sign-in ids out of uvicorn's access log."""

    _SECRET = re.compile(r"(/(?:mcp|signin)/)[^\s/?\"]+")

    def _clean(self, value):
        return self._SECRET.sub(r"\1<secret>", value) if isinstance(value, str) else value

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._clean(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._clean(arg) for arg in record.args)
        return True
