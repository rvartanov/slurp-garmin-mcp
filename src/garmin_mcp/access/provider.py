"""The OAuth authorization server: registration, codes, tokens.

The MCP SDK's handlers do the protocol checks (PKCE, redirect address, client
authentication); this module decides and stores.
"""

import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from garmin_mcp.access.settings import AccessSettings, is_loopback_name
from garmin_mcp.access.store import ACCESS_TOKEN_SECONDS, Store, _hash

READ_SCOPE = "garmin:read"
WRITE_SCOPE = "garmin:write"
# offline_access: some clients ask for it by name; every client gets a refresh token.
SCOPES = (READ_SCOPE, WRITE_SCOPE, "offline_access")

CODE_SECONDS = 60
SIGN_IN_SECONDS = 900
MAX_PENDING = 500
MAX_REDIRECT_URI = 2000
MAX_CLIENT_METADATA = 16 * 1024


@dataclass
class PendingSignIn:
    """One sign-in under way, from /authorize to the redirect back."""

    id: str
    client_id: str
    client_name: str
    client_metadata: dict
    params: AuthorizationParams
    expires_at: float
    browser: str | None = None  # hash of the cookie of the browser that opened it
    busy: bool = False
    # Set while waiting for the Garmin verification code.
    garmin: Any = None
    mfa_state: Any = None
    mfa_tries: int = 0
    email: str = field(default="", repr=False)
    invitation_id: str | None = None
    invitation_can_write: bool = True
    wants_write: bool = False

    @property
    def offers_write(self) -> bool:
        """False when the client asked for reading only."""
        asked = set(self.params.scopes or ()) & {READ_SCOPE, WRITE_SCOPE}
        return not asked or WRITE_SCOPE in asked

    @property
    def redirect_origin(self) -> str:
        parts = urlsplit(str(self.params.redirect_uri))
        return f"{parts.scheme}://{parts.netloc}"


class Code(AuthorizationCode):
    person_id: str
    can_write: bool


class Client(OAuthClientInformationFull):
    def validate_scope(self, requested_scope: str | None) -> list[str] | None:
        """Leave out what this server does not know instead of refusing: the
        person at the sign-in page decides the rights, not the client."""
        known = [s for s in SCOPES if s in (requested_scope or "").split()]
        return known or None


def _scopes(can_write: bool) -> list[str]:
    return [READ_SCOPE, WRITE_SCOPE] if can_write else [READ_SCOPE]


class Provider:
    """Codes and sign-ins live in memory (one process, minutes); the rest in
    the store."""

    def __init__(self, store: Store, settings: AccessSettings, clock=time.time):
        self._store = store
        self._settings = settings
        self._clock = clock
        self._pending: dict[str, PendingSignIn] = {}
        self._codes: dict[str, Code] = {}
        # code -> grant it became, to end that grant when the code comes back.
        self._used_codes: dict[str, tuple[float, str]] = {}

    # --- Clients ------------------------------------------------------------

    def _redirect_allowed(self, uri: str) -> bool:
        parts = urlsplit(uri)
        if parts.username is not None or parts.fragment:
            return False
        if parts.scheme == "http":
            return is_loopback_name(parts.hostname)
        return parts.scheme == "https" and parts.hostname in self._settings.redirect_hosts

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not uris or len(uris) > 10 or any(len(uri) > MAX_REDIRECT_URI for uri in uris):
            raise RegistrationError("invalid_redirect_uri", "Register 1 to 10 redirect addresses.")
        if not all(self._redirect_allowed(uri) for uri in uris):
            raise RegistrationError(
                "invalid_redirect_uri",
                "This server does not send sign-ins to that address. Its administrator can "
                "allow the host with GARMIN_MCP_OAUTH_REDIRECT_HOSTS.",
            )
        if client_info.token_endpoint_auth_method not in (
            "none",
            "client_secret_post",
            "client_secret_basic",
        ):
            raise RegistrationError("invalid_client_metadata", "Unsupported client authentication.")
        name = "".join(ch for ch in client_info.client_name or "" if ch.isprintable()).strip()
        client_info.client_name = name[:80] or None
        asked = (client_info.scope or "").split()
        client_info.scope = " ".join(s for s in SCOPES if s in asked) or " ".join(SCOPES)
        # The SDK sends client_info to the client after this call.
        if client_info.client_secret is not None:
            client_info.client_secret = self._store.client_secret(client_info.client_id)
        kept = {
            "client_id": client_info.client_id,
            "client_name": client_info.client_name,
            "redirect_uris": uris,
            "token_endpoint_auth_method": client_info.token_endpoint_auth_method,
            "grant_types": client_info.grant_types,
            "response_types": client_info.response_types,
            "scope": client_info.scope,
        }
        if len(json.dumps(kept)) > MAX_CLIENT_METADATA:
            raise RegistrationError("invalid_client_metadata", "Too much metadata.")
        self._store.add_client(client_info.client_id, kept)

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        metadata = self._store.client(client_id)
        if metadata is None:
            return None
        client = Client.model_validate(metadata)
        if client.token_endpoint_auth_method != "none":
            client.client_secret = self._store.client_secret(client_id)
        return client

    # --- Sign-ins under way -------------------------------------------------

    def _sweep(self) -> None:
        now = self._clock()
        self._pending = {k: v for k, v in self._pending.items() if v.expires_at > now}
        self._codes = {k: v for k, v in self._codes.items() if v.expires_at > now}
        self._used_codes = {k: v for k, v in self._used_codes.items() if v[0] > now}

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Start a sign-in and return its page."""
        # The list of hosts may have become shorter since the client registered.
        if not self._redirect_allowed(str(params.redirect_uri)):
            raise AuthorizeError("unauthorized_client", "Redirect address not allowed.")
        if params.resource is not None and params.resource.rstrip("/") not in (
            self._settings.resource,
            self._settings.public_url,
        ):
            raise AuthorizeError("invalid_request", "Unknown resource.")
        if params.scopes is None and client.scope:
            params.scopes = client.scope.split()
        self._sweep()
        if len(self._pending) >= MAX_PENDING:
            # Make room instead of refusing, or a stranger could keep everyone
            # out: first a page nobody opened, then the oldest one.
            # One that waits for the Garmin code goes last.
            idle = [p for p in self._pending.values() if not p.busy]
            if not idle:
                raise AuthorizeError("temporarily_unavailable", "Too many sign-ins at once.")
            self.drop(min(idle, key=lambda p: (p.garmin is not None, p.browser is not None)))
        pending = PendingSignIn(
            id=secrets.token_urlsafe(32),
            client_id=client.client_id or "",
            client_name=client.client_name or "",
            client_metadata=self._store.client(client.client_id or "") or {},
            params=params,
            expires_at=self._clock() + SIGN_IN_SECONDS,
        )
        self._pending[pending.id] = pending
        return f"{self._settings.public_url}/signin/{pending.id}"

    def pending(self, pending_id: str) -> PendingSignIn | None:
        self._sweep()
        return self._pending.get(pending_id)

    def drop(self, pending: PendingSignIn) -> None:
        self._pending.pop(pending.id, None)
        pending.garmin = pending.mfa_state = None

    def issue_code(self, pending: PendingSignIn, person_id: str, can_write: bool) -> str:
        """End the sign-in with an authorization code."""
        # Its registration may have made room for others in the meantime.
        self._store.keep_client(pending.client_id, pending.client_metadata)
        value = secrets.token_urlsafe(32)
        self._codes[_hash(value)] = Code(
            code=value,
            scopes=_scopes(can_write),
            expires_at=self._clock() + CODE_SECONDS,
            client_id=pending.client_id,
            code_challenge=pending.params.code_challenge,
            redirect_uri=pending.params.redirect_uri,
            redirect_uri_provided_explicitly=pending.params.redirect_uri_provided_explicitly,
            resource=self._settings.resource,
            subject=person_id,
            person_id=person_id,
            can_write=can_write,
        )
        self.drop(pending)
        return value

    # --- Tokens -------------------------------------------------------------

    async def load_authorization_code(self, client, authorization_code: str) -> Code | None:
        self._sweep()
        key = _hash(authorization_code)
        used = self._used_codes.get(key)
        if used is not None:
            # RFC 6749 4.1.2: a code that comes back may have been stolen.
            if self._store.revoke(used[1]):
                self._store.log("code_reused", "a used code came back; the connection was ended")
            return None
        code = self._codes.get(key)
        return code if code is not None and code.client_id == client.client_id else None

    async def exchange_authorization_code(self, client, authorization_code: Code) -> OAuthToken:
        key = _hash(authorization_code.code)
        if self._codes.pop(key, None) is None:
            raise TokenError("invalid_grant", "authorization code does not exist")
        person = self._store.person(authorization_code.person_id)
        if person is None:
            raise TokenError("invalid_grant", "authorization code does not exist")
        grant_id, access, refresh = self._store.create_oauth_grant(
            person["id"],
            client.client_id,
            client.client_name or "Unnamed app",
            authorization_code.can_write,
            self._settings.resource,
        )
        self._used_codes[key] = (self._clock() + SIGN_IN_SECONDS, grant_id)
        self._store.log("connected", f"{client.client_name or 'Unnamed app'} ({person['label']})")
        return self._answer(access, refresh, authorization_code.can_write)

    async def load_refresh_token(self, client, refresh_token: str) -> RefreshToken | None:
        row = self._store.token(refresh_token, "refresh", self._settings.resource)
        if row is None or row["client_id"] != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row["client_id"],
            # Everything the client may ask again; the rights are the grant's.
            scopes=list(SCOPES),
            expires_at=row["expires_at"],
            resource=row["resource"],
            subject=row["person_id"],
        )

    async def exchange_refresh_token(
        self, client, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        # Not narrowed to ``scopes``: the rights are the connection's, so the
        # administrator can change them without a new sign-in. The answer says
        # which rights the token really has.
        pair = self._store.rotate(refresh_token.token, self._settings.resource)
        row = self._store.token(pair[0], "access", self._settings.resource) if pair else None
        if pair is None or row is None:
            raise TokenError("invalid_grant", "refresh token does not exist")
        return self._answer(pair[0], pair[1], bool(row["can_write"]))

    @staticmethod
    def _answer(access: str, refresh: str, can_write: bool) -> OAuthToken:
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_SECONDS,
            scope=" ".join(_scopes(can_write)),
            refresh_token=refresh,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Only for the revocation endpoint; requests go through the gate."""
        row = self._store.token(token, "access", self._settings.resource)
        if row is None:
            return None
        return AccessToken(
            token=token, client_id=row["client_id"], scopes=_scopes(bool(row["can_write"]))
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind = "refresh" if isinstance(token, RefreshToken) else "access"
        row = self._store.token(token.token, kind, self._settings.resource)
        if row is not None and self._store.revoke(row["grant_id"]):
            self._store.log("disconnected", "an app ended its own connection")
