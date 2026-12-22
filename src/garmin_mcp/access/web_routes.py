"""The HTTP side of the sign-in: metadata, OAuth endpoints and the pages."""

import asyncio
import hmac
import secrets
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import anyio
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectTooManyRequestsError,
)
from mcp.server.auth.provider import construct_redirect_uri
from mcp.server.auth.routes import cors_middleware, create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from garmin_mcp import http_auth
from garmin_mcp.access import gate, pages
from garmin_mcp.access.accounts import People
from garmin_mcp.access.provider import SCOPES, PendingSignIn, Provider
from garmin_mcp.access.settings import AccessSettings
from garmin_mcp.access.store import Store, _hash

MAX_FORM_BYTES = 16 * 1024
MAX_CODE_TRIES = 5
# Garmin sign-ins at the same time; each takes a thread for up to a minute.
GARMIN_LOGINS = 4


class RequestCounter(http_auth.FailedAuthLimiter):
    """The same counter for requests that are not failures: silent."""

    MAX_FAILURES = 30
    WINDOW_SECONDS = 3600
    # When the proxy does not pass on the client address, everyone has the same
    # one. That is never blocked, or a stranger could lock everybody out.
    SHARED = ("unknown", "127.0.0.1", "::1")

    def __init__(self):
        super().__init__()
        self._logger = _Silent()


class _Silent:
    def warning(self, *_args) -> None:
        pass


class AuthorizeCounter(RequestCounter):
    MAX_FAILURES = 60


class SignInLimiter(http_auth.FailedAuthLimiter):
    """Failed sign-ins per address and per Garmin account.

    Unlike a wrong token on the MCP endpoint, a throttled address or account
    is refused before the attempt: each one is a sign-in at Garmin.
    """

    def __init__(self):
        super().__init__()
        self._accounts = _AccountFailures()

    def blocked(self, scope, account: str | None) -> bool:
        now = self._clock()
        address = self._address(scope)
        started, count = self._failures.get(self._bucket(address), (now, 0))
        if address not in RequestCounter.SHARED and count >= self.MAX_FAILURES and now - started < self.WINDOW_SECONDS:
            return True
        return account is not None and self._accounts.count(account) >= _AccountFailures.LIMIT

    def failed(self, scope, account: str | None) -> None:
        self.record_failure(scope, "sign-in")
        if account is not None:
            self._accounts.add(account)


class _AccountFailures(RequestCounter):
    LIMIT = 5
    WINDOW_SECONDS = 900

    def count(self, account: str) -> int:
        started, count = self._failures.get(account, (0.0, 0))
        return count if self._clock() - started < self.WINDOW_SECONDS else 0

    def add(self, account: str) -> None:
        now = self._clock()
        started, count = self._failures.pop(account, (now, 0))
        if now - started >= self.WINDOW_SECONDS:
            started, count = now, 0
        while len(self._failures) >= self.MAX_CLIENTS:
            self._failures.popitem(last=False)
        self._failures[account] = (started, count + 1)


class SignInWeb:
    def __init__(
        self,
        store: Store,
        settings: AccessSettings,
        provider: Provider,
        people: People,
        is_cn: bool = False,
    ):
        self._store = store
        self._settings = settings
        self._provider = provider
        self._people = people
        self._is_cn = is_cn
        self._limiter = SignInLimiter()
        self._registrations = RequestCounter()
        self._authorizations = AuthorizeCounter()
        self._logins = anyio.CapacityLimiter(GARMIN_LOGINS)
        self._cookie = ("__Host-" if settings.secure else "") + "slurp-signin"

    # --- Routes -------------------------------------------------------------

    def routes(self) -> list[Route]:
        url = self._settings.public_url
        sdk = {
            route.path: route
            for route in create_auth_routes(
                self._provider,
                AnyHttpUrl(url),
                client_registration_options=ClientRegistrationOptions(
                    enabled=True, default_scopes=list(SCOPES)
                ),
                revocation_options=RevocationOptions(enabled=True),
            )
        }
        methods = ["none", "client_secret_post", "client_secret_basic"]
        server = {
            "issuer": url,
            "authorization_endpoint": f"{url}/authorize",
            "token_endpoint": f"{url}/token",
            "registration_endpoint": f"{url}/register",
            "revocation_endpoint": f"{url}/revoke",
            "scopes_supported": list(SCOPES),
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": methods,
            "revocation_endpoint_auth_methods_supported": methods,
            "authorization_response_iss_parameter_supported": True,
        }
        resource = {
            "resource": self._settings.resource,
            "authorization_servers": [url],
            "scopes_supported": list(SCOPES[:2]),
            "bearer_methods_supported": ["header"],
            "resource_name": "Slurp garmin-mcp",
        }

        def metadata(document: dict):
            async def answer(_request: Request) -> Response:
                return JSONResponse(document)

            return cors_middleware(answer, ["GET", "OPTIONS"])

        async def asset(request: Request) -> Response:
            return pages.asset(request.path_params["name"])

        return [
            Route(gate.SERVER_METADATA_PATH, metadata(server), methods=["GET", "OPTIONS"]),
            *(
                Route(path, metadata(resource), methods=["GET", "OPTIONS"])
                for path in (
                    gate.RESOURCE_METADATA_PATH,
                    gate.RESOURCE_METADATA_PATH + gate.MCP_PATH,
                )
            ),
            # GET only, with a bounded query: what it holds stays in memory.
            Route(
                "/authorize",
                _Counted(_AddIssuer(sdk["/authorize"].app, url), self._authorizations, "GET"),
                methods=["GET"],
            ),
            sdk["/token"],
            sdk["/revoke"],
            Route(
                "/register",
                _Counted(sdk["/register"].app, self._registrations),
                methods=["POST", "OPTIONS"],
            ),
            Route("/signin/{id}", self.sign_in, methods=["GET", "POST"]),
            Route("/assets/{name}", asset, methods=["GET"]),
        ]

    # --- The page -----------------------------------------------------------

    async def sign_in(self, request: Request) -> Response:
        pending = self._provider.pending(request.path_params["id"])
        if pending is None:
            return self._gone(request)
        if request.method == "HEAD":
            # A link checker must not become the browser this page belongs to.
            return Response(headers={"Cache-Control": "no-store"})
        if request.method == "GET":
            return self._open(request, pending)
        # The form came from this server's own page, in the browser that
        # opened it. A proxy may strip Origin, so Sec-Fetch-Site counts.
        site = request.headers.get("sec-fetch-site")
        cookie = request.cookies.get(self._cookie, "")
        if (
            site not in (None, "same-origin")
            or pending.browser is None
            or not hmac.compare_digest(_hash(cookie), pending.browser)
        ):
            return self._gone(request)
        form = await self._form(request)
        if form is None:
            return Response(status_code=413)
        if pending.busy:
            # A second press while Garmin is still busy with the first.
            return self._show(request, pending, "error_garmin", 409)
        pending.busy = True
        try:
            if form.get("action") == "cancel":
                return self._cancel(pending)
            if pending.garmin is not None:
                return await self._check_code(request, pending, form.get("code", ""))
            return await self._check_sign_in(request, pending, form)
        finally:
            pending.busy = False

    def _open(self, request: Request, pending: PendingSignIn) -> Response:
        """Show the page; the first browser that opens it is the only one."""
        cookie = request.cookies.get(self._cookie, "")
        if pending.browser is None:
            if len(cookie) < 40:
                cookie = secrets.token_urlsafe(32)
            pending.browser = _hash(cookie)
        elif not hmac.compare_digest(_hash(cookie), pending.browser):
            return self._gone(request)
        response = self._show(request, pending)
        response.set_cookie(
            self._cookie,
            cookie,
            max_age=3600,
            httponly=True,
            secure=self._settings.secure,
            samesite="lax",
            path="/",
        )
        return response

    def _show(
        self,
        request: Request,
        pending: PendingSignIn,
        error: str | None = None,
        status: int = 200,
        **filled,
    ) -> Response:
        secure = self._settings.secure
        if pending.garmin is not None:
            return pages.garmin_code(request, pending, secure=secure, error=error, status=status)
        return pages.sign_in(
            request,
            pending,
            open_sign_in=self._settings.open_sign_in,
            secure=secure,
            error=error,
            status=status,
            **filled,
        )

    def _gone(self, request: Request) -> Response:
        return pages.gone(request, self._settings.secure)

    @staticmethod
    async def _form(request: Request) -> dict[str, str] | None:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_FORM_BYTES:
                return None
        return dict(parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True))

    async def _check_sign_in(self, request: Request, pending: PendingSignIn, form: dict):
        code = form.get("invitation", "").strip()
        email = form.get("email", "").strip()[:254]
        password = form.get("password", "")[:256]
        wants_write = form.get("access") == "write" and pending.offers_write
        account = self._store.email_key(email) if email else None

        def refuse(
            error: str, status: int = 400, count: bool = True, against: str | None = account
        ) -> Response:
            if count:
                self._limiter.failed(request.scope, against)
                self._store.log("refused", error.removeprefix("error_"))
            return self._show(request, pending, error, status, email=email, write=wants_write)

        if self._limiter.blocked(request.scope, account):
            return refuse("error_throttled", 429, count=False)
        if not code and not (email and password):
            return refuse("error_input", count=False)

        invitation = None
        if code:
            invitation = self._store.find_invitation(code)
            if invitation is None:
                return refuse("error_invitation")
            if invitation["person_id"] is not None:
                # For an account that is signed in here already.
                if self._store.use_invitation(invitation["id"]) is None:
                    return refuse("error_invitation")
                return self._finish(
                    pending, invitation["person_id"], wants_write and bool(invitation["can_write"])
                )
            if not (email and password):
                return refuse("error_garmin_needed", count=False)
        elif not self._settings.open_sign_in and self._store.person_by_email(email) is None:
            # Not admitted: Garmin never sees this attempt. The answer is the
            # one for a wrong password and takes about as long.
            await asyncio.sleep(1 + secrets.randbelow(2000) / 1000)
            return refuse("error_login")

        pending.email = email
        pending.invitation_id = invitation["id"] if invitation else None
        pending.wants_write = wants_write
        garmin = Garmin(email=email, password=password, is_cn=self._is_cn, return_on_mfa=True)

        def log_in():
            # On the client directly: Garmin.login() without a token store
            # falls back to $GARMINTOKENS, the server's own account.
            status, state = garmin.client.login(email, password, return_on_mfa=True)
            garmin.password = None
            if status != "needs_mfa":
                garmin._load_profile_and_settings()
            return status, state

        try:
            status, state = await anyio.to_thread.run_sync(log_in, limiter=self._logins)
        except GarminConnectAuthenticationError:
            return refuse("error_login")
        except GarminConnectTooManyRequestsError:
            return refuse("error_busy", 503, against=None)
        except Exception as exc:  # noqa: BLE001 - any library or network error
            self._store.log("garmin_error", type(exc).__name__)
            return refuse("error_garmin", 502, against=None)
        if status == "needs_mfa":
            pending.garmin, pending.mfa_state, pending.mfa_tries = garmin, state, 0
            return self._show(request, pending)
        return await self._admit(request, pending, garmin)

    async def _check_code(self, request: Request, pending: PendingSignIn, code: str) -> Response:
        garmin = pending.garmin
        code = "".join(ch for ch in code if ch.isalnum())[:12]
        if not code:
            return self._show(request, pending, "error_code", 400)
        try:
            await anyio.to_thread.run_sync(
                lambda: garmin.resume_login(pending.mfa_state, code), limiter=self._logins
            )
        except GarminConnectAuthenticationError:
            pending.mfa_tries += 1
            self._limiter.failed(request.scope, self._store.email_key(pending.email))
            self._store.log("refused", "code")
            if pending.mfa_tries >= MAX_CODE_TRIES:
                self._provider.drop(pending)
                return self._gone(request)
            return self._show(request, pending, "error_code", 400)
        except GarminConnectTooManyRequestsError:
            self._limiter.failed(request.scope, None)
            return self._show(request, pending, "error_busy", 503)
        except Exception as exc:  # noqa: BLE001
            self._store.log("garmin_error", type(exc).__name__)
            self._limiter.failed(request.scope, None)
            pending.garmin = pending.mfa_state = None
            return self._show(request, pending, "error_garmin", 502)
        return await self._admit(request, pending, garmin)

    async def _admit(self, request: Request, pending: PendingSignIn, garmin: Garmin) -> Response:
        """Garmin confirmed the account; is its owner welcome here?"""

        def profile_id() -> str:
            profile = garmin.client.connectapi("/userprofile-service/socialProfile")
            value = profile.get("profileId") if isinstance(profile, dict) else None
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError("no profile id")
            return str(value)

        pending.garmin = pending.mfa_state = None
        if not garmin.client.di_token:
            # Garmin gave a short web session only; it cannot be kept.
            self._limiter.failed(request.scope, None)
            self._store.log("garmin_error", "no lasting session")
            return self._show(request, pending, "error_garmin", 502)
        try:
            profile = await anyio.to_thread.run_sync(profile_id, limiter=self._logins)
        except Exception as exc:  # noqa: BLE001
            self._store.log("garmin_error", type(exc).__name__)
            return self._show(request, pending, "error_garmin", 502)
        person = self._store.admit(
            profile, pending.email, pending.invitation_id, self._settings.open_sign_in
        )
        if person is None:
            self._limiter.failed(request.scope, None)
            self._store.log("refused", "not admitted")
            return self._show(request, pending, "error_invitation", 400)
        await anyio.to_thread.run_sync(
            self._people.signed_in, person["id"], garmin.client.dumps()
        )
        self._store.log("signed_in", person["label"])
        return self._finish(
            pending, person["id"], pending.wants_write and bool(person["can_write"])
        )

    # --- Back to the client -------------------------------------------------

    def _finish(self, pending: PendingSignIn, person_id: str, can_write: bool) -> Response:
        code = self._provider.issue_code(pending, person_id, can_write)
        return self._back(pending, code=code)

    def _cancel(self, pending: PendingSignIn) -> Response:
        self._provider.drop(pending)
        return self._back(pending, error="access_denied")

    def _back(self, pending: PendingSignIn, **answer) -> Response:
        return RedirectResponse(
            construct_redirect_uri(
                str(pending.params.redirect_uri),
                **answer,
                state=pending.params.state,
                iss=self._settings.public_url,
            ),
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )


class _Counted:
    """Open to strangers, so limited in number per address and in size."""

    MAX_QUERY_BYTES = 8 * 1024

    def __init__(self, app, counter: RequestCounter, method: str = "POST"):
        self._app = app
        self._counter = counter
        self._method = method

    async def __call__(self, scope, receive, send):
        if len(scope["query_string"]) > self.MAX_QUERY_BYTES:
            await Response(status_code=414)(scope, receive, send)
            return
        shared = self._counter._address(scope) in RequestCounter.SHARED
        if scope["method"] == self._method and not shared:
            retry_after = self._counter.record_failure(scope, "")
            if retry_after is not None:
                await http_auth._too_many_failures(retry_after)(scope, receive, send)
                return
        await self._app(scope, receive, send)


class _AddIssuer:
    """RFC 9207: errors the SDK sends back to a client name the issuer too."""

    def __init__(self, app, issuer: str):
        self._app = app
        self._issuer = issuer

    async def __call__(self, scope, receive, send):
        async def add(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (name, self._location(value) if name.lower() == b"location" else value)
                    for name, value in message.get("headers", [])
                ]
            await send(message)

        await self._app(scope, receive, add)

    def _location(self, value: bytes) -> bytes:
        location = value.decode("latin-1")
        if location.startswith(f"{self._issuer}/signin/"):
            return value
        parts = urlsplit(location)
        query = "&".join(filter(None, (parts.query, urlencode({"iss": self._issuer}))))
        return urlunsplit(parts._replace(query=query)).encode("latin-1")
