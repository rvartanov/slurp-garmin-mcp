"""Whose Garmin session a tool call uses.

The tool modules share one ``garmin_client``. With the access layer on, that
is a ``PersonClient``, which looks up the person of the current call and hands
the call to that person's own Garmin client. Without a person there is no
client: a request that lost its grant fails instead of using somebody's data.
"""

import sys
import threading
import time
from collections import Counter, defaultdict
from contextvars import ContextVar
from dataclasses import dataclass

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from garmin_mcp import token_utils
from garmin_mcp.access.store import SERVER_PERSON, Grant, Store

# Key in the ASGI scope; only the gate writes it.
SCOPE_KEY = "garmin_mcp.grant"

_current: ContextVar[Grant | None] = ContextVar("garmin_mcp_grant", default=None)


def current_grant() -> Grant | None:
    return _current.get()


def use_grant(grant: Grant):
    """Set the grant for this call; returns the token for ``release``."""
    return _current.set(grant)


def release(token) -> None:
    _current.reset(token)


def foreign_person() -> str | None:
    """The person of this call when it is not the server's own account."""
    grant = _current.get()
    return None if grant is None or grant.person_id == SERVER_PERSON else grant.person_id


def save_on_refresh(garmin: Garmin, save) -> None:
    """Store the Garmin session encrypted instead of as a plain token file.

    The library calls ``client.dump(client._tokenstore_path)`` after every
    token refresh; both are replaced on this one instance.
    """
    garmin.client.dump = lambda _path: save(garmin.client.dumps())
    garmin.client._tokenstore_path = "encrypted"


# What says something about Garmin, unlike a wrong date in a tool call.
GARMIN_ERRORS = (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)


@dataclass
class Health:
    """How the calls to Garmin for one person went since the server started."""

    last_success: float | None = None
    last_error: float | None = None
    error: str = ""


class _Watched:
    """Notes for each call of a Garmin client whether it worked."""

    def __init__(self, target, health: Health):
        self._target = target
        self._health = health

    def __getattr__(self, name):
        value = getattr(self._target, name)
        if name == "client":
            return _Watched(value, self._health)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            try:
                result = value(*args, **kwargs)
            except GARMIN_ERRORS as exc:
                self._health.last_error, self._health.error = time.time(), type(exc).__name__
                raise
            self._health.last_success = time.time()
            return result

        return call


class People:
    """The Garmin clients of the people who signed in, made on first use."""

    # Try a failed login again after this long, not on every call.
    RETRY_SECONDS = 60

    def __init__(self, store: Store, server_client, make_pending, is_cn: bool = False):
        self._store = store
        self._make_pending = make_pending
        self._is_cn = is_cn
        self._lock = threading.Lock()
        self._health: defaultdict[str, Health] = defaultdict(Health)
        # Apart from _lock: a slow write must not hold up everyone's calls.
        self._saving = threading.Lock()
        self._clients = {SERVER_PERSON: (server_client, 0.0)}
        # Goes up at each sign-in: an older client no longer saves its session.
        self._sign_ins: Counter[str] = Counter()

    def client(self, person_id: str):
        with self._lock:
            known = self._clients.get(person_id)
            if known is not None:
                client, started = known
                stale = (
                    person_id != SERVER_PERSON
                    and client.login_state() == "failed"
                    and time.monotonic() - started > self.RETRY_SECONDS
                )
                if not stale:
                    return client
            client = self._make_pending()
            client.start(lambda: self._login(person_id))
            self._clients[person_id] = (client, time.monotonic())
            return client

    def health(self, person_id: str) -> Health:
        return self._health[person_id]

    def login_state(self, person_id: str) -> str:
        """"pending", "ready", "failed", or "idle" when not used yet."""
        known = self._clients.get(person_id)
        return known[0].login_state() if known else "idle"

    def renew_server_account(self, garmin: Garmin) -> None:
        """Use a new sign-in for the server's own account, without a restart."""
        path = token_utils.get_token_path()
        pending = self._clients[SERVER_PERSON][0]
        with self._saving:
            go_on = pending.retire()
            try:
                garmin.client.dump(path)
                token_utils.secure_token_dir(path)
            except BaseException:
                go_on()
                raise
            garmin.client._tokenstore_path = path
            copy = token_utils.requested_token_base64_path()
            if copy:
                try:
                    token_utils.write_token_base64(path, copy)
                except OSError as exc:
                    print(f"Could not write the base64 copy of the tokens: {exc}", file=sys.stderr)
        pending.replace(garmin)

    def signed_in(self, person_id: str, session: str) -> None:
        """Save a new Garmin session; the next call uses it."""
        with self._saving:
            self._forget(person_id)
            self._store.save_session(person_id, session)
            # Also a client made in between, from the old session.
            self._forget(person_id)

    def _forget(self, person_id: str) -> None:
        with self._lock:
            self._sign_ins[person_id] += 1
            self._clients.pop(person_id, None)

    def _saver(self, person_id: str):
        with self._lock:
            mine = self._sign_ins[person_id]

        def save(session: str) -> None:
            with self._saving:
                if self._sign_ins[person_id] == mine:
                    self._store.save_session(person_id, session)

        return save

    def _login(self, person_id: str) -> Garmin:
        ended = RuntimeError(
            "The Garmin session of this connection has ended. Disconnect this server in "
            "your app and connect it again to sign in to Garmin."
        )
        save = self._saver(person_id)
        session = self._store.load_session(person_id)
        if session is None:
            raise ended
        garmin = Garmin(is_cn=self._is_cn)
        save_on_refresh(garmin, save)
        try:
            garmin.login(session)
        except GarminConnectAuthenticationError as exc:
            raise ended from exc
        return garmin


class PersonClient:
    """Stands in for the Garmin client; every lookup goes to the right person."""

    def __init__(self, people: People):
        self._people = people

    def __getattr__(self, name):
        grant = _current.get()
        if grant is None:
            raise PermissionError("No Garmin account belongs to this request.")
        person_id = grant.person_id
        return getattr(
            _Watched(self._people.client(person_id), self._people.health(person_id)), name
        )


def grant_of_request(request) -> Grant | None:
    """The grant the gate put on an HTTP request, or None."""
    return None if request is None else request.scope.get(SCOPE_KEY)

