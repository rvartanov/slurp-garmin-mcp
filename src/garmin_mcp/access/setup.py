"""Puts the access layer around the HTTP server."""

import logging

from garmin_mcp.access.accounts import People
from garmin_mcp.access.gate import AccessGate, RedactAccessPaths
from garmin_mcp.access.provider import Provider
from garmin_mcp.access.settings import AccessSettings
from garmin_mcp.access.store import Store
from garmin_mcp.access.web_routes import SignInWeb


def install(
    fastmcp,
    store: Store,
    settings: AccessSettings,
    people: People,
    http_token: str | None,
    url_secret: str | None,
    is_cn: bool = False,
) -> None:
    from garmin_mcp import http_auth

    provider = Provider(store, settings)
    web = SignInWeb(store, settings, provider, people, is_cn)
    fastmcp._custom_starlette_routes.extend(web.routes())
    http_auth._wrap_http_apps(
        fastmcp, lambda app: AccessGate(app, store, settings, http_token, url_secret)
    )
    filters = [RedactAccessPaths()]
    if url_secret:
        filters.append(http_auth._RedactUrlSecret(url_secret))
    for name in ("uvicorn.access", "uvicorn.error"):
        for item in filters:
            logging.getLogger(name).addFilter(item)
