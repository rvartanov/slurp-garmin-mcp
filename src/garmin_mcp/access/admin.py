"""The admin pages, on a listen address of their own.

The public address does not know these pages, so they can stay on a private
network. One administrator, one password (``garmin-mcp-access
admin-password``); sessions live in memory.
"""

import hashlib
import hmac
import secrets
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from garmin_mcp.access import admin_pages as pages
from garmin_mcp.access import garmin_login
from garmin_mcp.access.accounts import People
from garmin_mcp.access.pages import asset
from garmin_mcp.access.settings import AccessSettings
from garmin_mcp.access.store import SERVER_PERSON, Store
from garmin_mcp.access.web_routes import MAX_CODE_TRIES, RequestCounter, read_form

IDLE_SECONDS = 1800
SESSION_SECONDS = 12 * 3600
# Changes ask for the password again when it was typed longer ago than this.
FRESH_SECONDS = 600
MAX_SESSIONS = 100
MAX_DAYS = 365


@dataclass
class Session:
    password_hash: str
    started: float
    seen: float
    confirmed: float
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    # A sign-in to Garmin that waits for the verification code.
    garmin: object = None
    mfa_state: object = None
    mfa_tries: int = 0


class PasswordLimiter:
    """Wrong passwords per address and altogether.

    Unlike the public sign-in, an address that everybody shares is blocked
    too: only the administrator has business here, and their session stays.
    """

    PER_ADDRESS = 5
    ALTOGETHER = 30
    WINDOW_SECONDS = 900

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._failures: list[tuple[float, str]] = []

    @staticmethod
    def _who(scope) -> str:
        return RequestCounter._bucket(RequestCounter._address(scope))

    def take(self, scope) -> bool:
        """Count an attempt before it is made; False when there were too many."""
        now = self._clock()
        self._failures = [f for f in self._failures if now - f[0] < self.WINDOW_SECONDS]
        who = self._who(scope)
        mine = sum(1 for _, address in self._failures if address == who)
        if mine >= self.PER_ADDRESS or len(self._failures) >= self.ALTOGETHER:
            return False
        self._failures.append((now, who))
        return True

    def succeeded(self, scope) -> None:
        who = self._who(scope)
        self._failures = [f for f in self._failures if f[1] != who]


class AdminWeb:
    def __init__(
        self,
        store: Store,
        settings: AccessSettings,
        people: People,
        version: str = "",
        is_cn: bool = False,
    ):
        assert settings.admin is not None
        self._store = store
        self._settings = settings
        self._secure = settings.admin.secure
        self._people = people
        self._version = version
        self._is_cn = is_cn
        self._started = time.time()
        self._sessions: dict[str, Session] = {}
        self._limiter = PasswordLimiter()
        # A guess takes 64 MB for a moment, so one at a time.
        self._hashing = anyio.CapacityLimiter(1)
        self._renewing = anyio.CapacityLimiter(1)
        self._cookie = ("__Host-" if self._secure else "") + "slurp-admin"

    def app(self):
        routes = [
            Route("/", self.overview, methods=["GET"]),
            Route("/signin", self.sign_in, methods=["GET", "POST"]),
            Route("/signout", self.sign_out, methods=["POST"]),
            Route("/invite", self.invite, methods=["GET", "POST"]),
            Route("/connection/{id}", self.connection, methods=["GET", "POST"]),
            Route("/person/{id}", self.person, methods=["GET", "POST"]),
            Route("/garmin", self.garmin, methods=["GET", "POST"]),
            Route("/log", self.log, methods=["GET"]),
            Route("/assets/{name}", _asset, methods=["GET"]),
        ]
        return _OwnHost(Starlette(routes=routes), urlsplit(self._settings.admin.url).netloc)

    # --- Sessions -----------------------------------------------------------

    def _session(self, request: Request) -> Session | None:
        key = _key(request.cookies.get(self._cookie, ""))
        session = self._sessions.get(key)
        if session is None:
            return None
        now = time.time()
        if (
            now - session.seen > IDLE_SECONDS
            or now - session.started > SESSION_SECONDS
            or session.password_hash != self._store.admin_password()
        ):
            del self._sessions[key]
            return None
        session.seen = now
        return session

    async def _password(self, request: Request, password: str) -> str | None:
        """None when right, else the error to show."""
        if not self._limiter.take(request.scope):
            return "error_throttled"
        right = await anyio.to_thread.run_sync(
            self._store.check_admin_password, password[:256], limiter=self._hashing
        )
        if right:
            self._limiter.succeeded(request.scope)
            return None
        self._store.log("refused", "admin password")
        return "error_password"

    @staticmethod
    def _same_origin(request: Request) -> bool:
        return request.headers.get("sec-fetch-site") in (None, "same-origin")

    async def sign_in(self, request: Request) -> Response:
        error = None if self._store.admin_password() else "error_no_password"
        if request.method == "POST" and error is None:
            form = await read_form(request)
            if form is None or not self._same_origin(request):
                return Response(status_code=400)
            error = await self._password(request, form.get("password", ""))
            stored = self._store.admin_password()
            if error is None and stored is not None:
                return self._start_session(stored)
        status = {None: 200, "error_throttled": 429}.get(error, 400)
        return pages.sign_in(request, self._secure, error, status if request.method == "POST" else 200)

    def _start_session(self, password_hash: str) -> Response:
        now = time.time()
        while len(self._sessions) >= MAX_SESSIONS:
            del self._sessions[min(self._sessions, key=lambda k: self._sessions[k].seen)]
        value = secrets.token_urlsafe(32)
        self._sessions[_key(value)] = Session(password_hash, now, now, now)
        self._store.log("admin", "signed in")
        response = _to("/")
        response.set_cookie(
            self._cookie,
            value,
            max_age=SESSION_SECONDS,
            httponly=True,
            secure=self._secure,
            samesite="strict",
            path="/",
        )
        return response

    async def sign_out(self, request: Request) -> Response:
        session = self._session(request)
        form = await read_form(request)
        if session is not None and self._valid(request, session, form):
            del self._sessions[_key(request.cookies.get(self._cookie, ""))]
        response = _to("/signin")
        response.delete_cookie(
            self._cookie, path="/", secure=self._secure, httponly=True, samesite="strict"
        )
        return response

    def _valid(self, request: Request, session: Session, form: dict | None) -> bool:
        return (
            form is not None
            and self._same_origin(request)
            and hmac.compare_digest(form.get("csrf", "").encode(), session.csrf.encode())
        )

    async def _change(self, request: Request, session: Session):
        """The form of a change, or the answer that stands in its way.

        A change needs a password that was typed not long ago; else a page
        asks for it and carries the form along.
        """
        form = await read_form(request)
        if form is None or not self._valid(request, session, form):
            return None, Response(status_code=400)
        password = form.pop("admin_password", None)
        if time.time() - session.confirmed <= FRESH_SECONDS:
            return form, None
        error = None
        if password is not None:
            error = await self._password(request, password)
            if error is None:
                session.confirmed = time.time()
                return form, None
        # The Garmin password does not travel through this page.
        carried = {k: v for k, v in form.items() if k not in ("csrf", "password", "code")}
        return None, pages.confirm(request, session, self._secure, carried, error)

    # --- Pages --------------------------------------------------------------

    async def overview(self, request: Request) -> Response:
        session = self._session(request)
        if session is None:
            return _to("/signin")
        return pages.overview(
            request,
            session,
            self._secure,
            version=self._version,
            started=self._started,
            address=self._settings.resource,
            state=self._people.login_state(SERVER_PERSON),
            health=self._people.health(SERVER_PERSON),
            people=self._store.people(),
            grants=self._store.grants(),
            invitations=self._store.open_invitations(),
        )

    async def log(self, request: Request) -> Response:
        session = self._session(request)
        if session is None:
            return _to("/signin")
        return pages.log(request, session, self._secure, self._store.events(100))

    async def connection(self, request: Request) -> Response:
        """One connection or one open invitation."""
        session = self._session(request)
        if session is None:
            return _to("/signin")
        item = request.path_params["id"]
        grant = self._store.grant(item)
        invitation = next((i for i in self._store.open_invitations() if i["id"] == item), None)
        if grant is None and invitation is None:
            return _to("/")
        if request.method == "GET":
            if grant is None:
                return pages.invitation(request, session, self._secure, invitation)
            return pages.connection(request, session, self._secure, grant)
        form, answer = await self._change(request, session)
        if form is None:
            return answer
        action = form.get("action")
        if action == "end":
            done = self._store.revoke(item) or self._store.withdraw_invitation(item)
        elif action in ("read", "write"):
            done = self._store.set_rights(item, action == "write")
        else:
            return Response(status_code=400)
        if done:
            self._store.log("admin", f"{action}: {(grant or invitation)['label']}")
        return _to("/" if action == "end" else f"/connection/{item}")

    async def person(self, request: Request) -> Response:
        session = self._session(request)
        if session is None:
            return _to("/signin")
        person = self._store.person(request.path_params["id"])
        if person is None or person["id"] == SERVER_PERSON:
            return _to("/")
        if request.method == "GET":
            return pages.person(
                request, session, self._secure, person, self._people.health(person["id"])
            )
        form, answer = await self._change(request, session)
        if form is None:
            return answer
        if form.get("action") != "remove":
            return Response(status_code=400)
        try:
            done = self._store.remove_person(person["id"])
        except OSError:
            # Access has ended; files stayed behind.
            self._store.log("admin", f"remove-person, files stayed behind: {person['label']}")
            return pages.failed(request, session, self._secure, "error_files")
        if done:
            self._store.log("admin", f"remove-person: {person['label']}")
        return _to("/")

    async def invite(self, request: Request) -> Response:
        session = self._session(request)
        if session is None:
            return _to("/signin")
        people = self._store.people()
        if request.method == "GET":
            return pages.invite(request, session, self._secure, people)
        form, answer = await self._change(request, session)
        if form is None:
            return answer
        label = "".join(ch for ch in form.get("label", "") if ch.isprintable()).strip()[:80]
        can_write = form.get("access") == "write"
        person_id = form.get("person") or None
        by_address = form.get("kind") == "address"
        days = form.get("days", "")
        days = int(days) if days.isdecimal() and len(days) < 4 else 0
        error = None
        if not label:
            error = "error_label"
        elif not 1 <= days <= MAX_DAYS and not (by_address and form.get("days", "") == ""):
            error = "error_days"
        elif person_id is not None and self._store.person(person_id) is None:
            person_id, error = None, "error_person"
        elif by_address and person_id is None:
            error = "error_address_person"
        if error is not None:
            return pages.invite(request, session, self._secure, people, form, error)
        if by_address:
            _, secret = self._store.create_address(person_id, label, can_write, days or None)
            self._store.log("admin", f"address: {label}")
            return pages.address(
                request, session, self._secure, f"{self._settings.resource}/{secret}"
            )
        _, code = self._store.create_invitation(label, can_write, days, person_id)
        self._store.log("admin", f"invite: {label}")
        return pages.invited(request, session, self._secure, self._settings.resource, code, days)

    async def garmin(self, request: Request) -> Response:
        """Sign the server's own account in to Garmin again."""
        session = self._session(request)
        if session is None:
            return _to("/signin")
        if request.method == "GET":
            if time.time() - session.confirmed > FRESH_SECONDS:
                # Ask first, so the Garmin password is not typed for nothing.
                return pages.confirm(request, session, self._secure, {"action": "open"}, None)
            return pages.garmin(request, session, self._secure)
        form, answer = await self._change(request, session)
        if form is None:
            return answer
        if form.get("action") == "open":
            return _to("/garmin")
        if form.get("action") == "cancel":
            session.garmin = session.mfa_state = None
            return _to("/")

        def refuse(error: str, status: int = 400) -> Response:
            return pages.garmin(request, session, self._secure, error, status)

        if self._people.login_state(SERVER_PERSON) == "pending" or self._renewing.borrowed_tokens:
            return refuse("error_pending", 409)
        garmin, code = session.garmin, "".join(c for c in form.get("code", "") if c.isalnum())[:12]
        email, password = form.get("email", "").strip()[:254], form.get("password", "")[:256]
        if garmin is not None and not code:
            return refuse("error_code")
        if garmin is None and not (email and password):
            return refuse("error_input")

        def renew():
            if garmin is not None:
                garmin_login.finish(garmin, session.mfa_state, code)
                self._people.renew_server_account(garmin)
                return None
            fresh, state = garmin_login.start(email, password, self._is_cn)
            if state is None:
                self._people.renew_server_account(fresh)
                return None
            return fresh, state

        try:
            waiting = await anyio.to_thread.run_sync(renew, limiter=self._renewing)
        except Exception as exc:  # noqa: BLE001 - any library, network or disk error
            error = garmin_login.error_key(exc)
            if garmin is not None:
                session.mfa_tries += 1
                if error == "error_login" and session.mfa_tries < MAX_CODE_TRIES:
                    return refuse("error_code")
                session.garmin = session.mfa_state = None
            self._store.log("garmin_error", type(exc).__name__)
            return refuse(error, 400 if error == "error_login" else 502)
        if waiting is not None:
            session.garmin, session.mfa_state = waiting
            session.mfa_tries = 0
            return pages.garmin(request, session, self._secure)
        session.garmin = session.mfa_state = None
        self._store.log("admin", "garmin sign-in renewed")
        return _to("/")


def _key(cookie: str) -> str:
    return hashlib.sha256(cookie.encode("utf-8", "replace")).hexdigest()


def _to(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers={"Cache-Control": "no-store"})


async def _asset(request: Request) -> Response:
    return asset(request.path_params["name"])


class _OwnHost:
    """Only answers to its own name, so another site cannot point its name at
    this address and read along (DNS rebinding)."""

    def __init__(self, app, host: str):
        self._app = app
        self._host = host.encode("ascii")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            hosts = [v.lower() for k, v in scope["headers"] if k.lower() == b"host"]
            if hosts != [self._host]:
                await PlainTextResponse("Unknown host", status_code=421)(scope, receive, send)
                return
        await self._app(scope, receive, send)


def serve(
    store: Store, settings: AccessSettings, people: People, version: str, is_cn: bool
) -> threading.Thread:
    """Serve the admin pages next to the MCP server. Raises OSError when the
    address cannot be used."""
    import uvicorn

    admin = settings.admin
    assert admin is not None
    family = socket.AF_INET6 if ":" in admin.host else socket.AF_INET
    listener = socket.create_server((admin.host, admin.port), family=family)
    app = AdminWeb(store, settings, people, version, is_cn).app()
    # No logging setup of its own: that is shared with the MCP server.
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, name="admin-pages", daemon=True
    )
    thread.start()
    print(f"Admin pages at {admin.url}, listening on {admin.host}:{admin.port}", file=sys.stderr)
    if store.admin_password() is None:
        print("No admin password yet: run garmin-mcp-access admin-password.", file=sys.stderr)
    return thread
