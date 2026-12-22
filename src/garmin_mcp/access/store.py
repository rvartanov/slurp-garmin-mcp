"""People, invitations, clients and tokens, in one SQLite file.

Codes, tokens and personal addresses are random and stored as SHA-256 only.
The Garmin session of each person is a file encrypted with AES-256-GCM under
a key derived from GARMIN_MCP_STORE_KEY. Everything is read per request, so a
revocation by another process (the command line) counts at once.
"""

import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# The person behind GARMINTOKENS: the account the server itself is logged in to.
SERVER_PERSON = "server"

ACCESS_TOKEN_SECONDS = 3600
REFRESH_TOKEN_SECONDS = 90 * 86400
# A client that lost the answer to a refresh may repeat it this long.
REFRESH_GRACE_SECONDS = 60
EVENT_DAYS = 90
MAX_EVENTS = 5000
UNUSED_CLIENT_SECONDS = 86400
MAX_UNUSED_CLIENTS = 1000
# 64 MB per guess (OWASP: N=2^16, r=8, p=2).
SCRYPT_N = 2**16

_SCHEMA = """
CREATE TABLE IF NOT EXISTS person (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    profile_key TEXT UNIQUE,
    email_key TEXT,
    can_write INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invitation (
    id TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    person_id TEXT REFERENCES person(id) ON DELETE CASCADE,
    can_write INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER
);
CREATE TABLE IF NOT EXISTS client (
    id TEXT PRIMARY KEY,
    metadata TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    connected INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS access_grant (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('oauth', 'address')),
    person_id TEXT NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    client_id TEXT REFERENCES client(id),
    label TEXT NOT NULL,
    can_write INTEGER NOT NULL,
    secret_hash TEXT UNIQUE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    last_used_at INTEGER
);
CREATE TABLE IF NOT EXISTS token (
    hash TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL REFERENCES access_grant(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    resource TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER,
    parent TEXT
);
CREATE INDEX IF NOT EXISTS token_grant ON token(grant_id);
CREATE TABLE IF NOT EXISTS setting (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event (
    id INTEGER PRIMARY KEY,
    at INTEGER NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Grant:
    """What one request may do: whose Garmin account, and whether to write."""

    person_id: str
    can_write: bool
    grant_id: str | None = None
    client_id: str | None = None


# stdio, the shared bearer token and the shared URL secret.
SERVER_GRANT = Grant(SERVER_PERSON, can_write=True)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=8, p=2, maxmem=2**27, dklen=32
    )


def normalize_code(code: str) -> str:
    """An invitation code as typed: case, spaces and dashes do not matter."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


# No 0/O and 1/I/L: the code is read aloud and typed over.
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


class Store:
    def __init__(self, directory: str, key: str, clock=time.time):
        self._dir = directory
        self._clock = clock
        self._lock = threading.RLock()
        self._sealing_key = self._derive(key, b"garmin-session")
        self._lookup_key = self._derive(key, b"lookup")
        self._client_key = self._derive(key, b"client-secret")
        for owned in (directory, os.path.join(directory, "people")):
            os.makedirs(owned, mode=0o700, exist_ok=True)
            os.chmod(owned, 0o700)
        path = os.path.join(directory, "access.db")
        # Create it owner-only before SQLite opens it (its -wal copies the mode).
        os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(_SCHEMA)
        self._db.execute(
            "INSERT OR IGNORE INTO person (id, label, can_write, created_at) VALUES (?, ?, 1, ?)",
            (SERVER_PERSON, "This server's own Garmin account", self.now()),
        )

    @staticmethod
    def _derive(key: str, purpose: bytes) -> bytes:
        return hmac.digest(key.encode("utf-8"), b"slurp-garmin-mcp/" + purpose, "sha256")

    def now(self) -> int:
        return int(self._clock())

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def _write(self):
        """One transaction, also against another process."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _one(self, sql: str, *args) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def _all(self, sql: str, *args) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _lookup(self, kind: str, value: str) -> str:
        """A keyed hash, so the file does not tell which e-mail address it holds."""
        return hmac.new(
            self._lookup_key, f"{kind}:{value}".encode(), "sha256"
        ).hexdigest()

    # --- Administrator password ---------------------------------------------

    def set_admin_password(self, password: str) -> None:
        salt = os.urandom(16)
        value = f"scrypt:{salt.hex()}:{_scrypt(password, salt).hex()}"
        with self._write() as db:
            db.execute(
                "INSERT INTO setting (name, value) VALUES ('admin_password', ?) "
                "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                (value,),
            )

    def admin_password(self) -> str | None:
        """The stored hash; it changes with the password."""
        row = self._one("SELECT value FROM setting WHERE name = 'admin_password'")
        return row["value"] if row else None

    def check_admin_password(self, password: str) -> bool:
        stored = self.admin_password()
        if stored is None:
            return False
        _, salt, digest = stored.split(":")
        return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), digest)

    # --- Log of sign-ins and refusals ---------------------------------------

    def log(self, kind: str, detail: str = "") -> None:
        """Record an event. Never pass a code, token, e-mail address or password."""
        now = self.now()
        with self._write() as db:
            db.execute(
                "INSERT INTO event (at, kind, detail) VALUES (?, ?, ?)", (now, kind, detail[:200])
            )
            db.execute(
                "DELETE FROM event WHERE at < ? OR id <= (SELECT MAX(id) FROM event) - ?",
                (now - EVENT_DAYS * 86400, MAX_EVENTS),
            )

    def events(self, limit: int = 50) -> list[sqlite3.Row]:
        return self._all("SELECT * FROM event ORDER BY id DESC LIMIT ?", limit)

    # --- People -------------------------------------------------------------

    def person(self, person_id: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM person WHERE id = ?", person_id)

    def people(self) -> list[sqlite3.Row]:
        return self._all("SELECT * FROM person ORDER BY rowid")

    def email_key(self, email: str) -> str:
        return self._lookup("email", email.strip().casefold())

    def person_by_email(self, email: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM person WHERE email_key = ?", self.email_key(email))

    def person_by_profile(self, profile_id: str) -> sqlite3.Row | None:
        return self._one(
            "SELECT * FROM person WHERE profile_key = ?", self._lookup("profile", profile_id)
        )

    def admit(
        self,
        profile_id: str,
        email: str,
        invitation_id: str | None,
        open_sign_in: bool,
        label: str = "",
    ) -> sqlite3.Row | None:
        """The person for a Garmin account that just signed in, or None.

        Uses up the invitation, in the same transaction. Without one, only a
        known person comes in, unless the server is open to everyone.
        """
        now = self.now()
        profile_key = self._lookup("profile", profile_id)
        with self._write() as db:
            invitation = None
            if invitation_id is not None:
                invitation = self._use_invitation(db, invitation_id, now)
                if invitation is None:
                    return None
            row = db.execute(
                "SELECT * FROM person WHERE profile_key = ?", (profile_key,)
            ).fetchone()
            if row is None and invitation is None and not open_sign_in:
                return None
            if row is None:
                person_id = secrets.token_hex(8)
                db.execute(
                    "INSERT INTO person (id, label, profile_key, email_key, can_write, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        person_id,
                        invitation["label"] if invitation else (label or "Open sign-in"),
                        profile_key,
                        self.email_key(email),
                        invitation["can_write"] if invitation else 1,
                        now,
                    ),
                )
            else:
                person_id = row["id"]
                db.execute(
                    "UPDATE person SET email_key = ?, can_write = ? WHERE id = ?",
                    (
                        self.email_key(email),
                        invitation["can_write"] if invitation else row["can_write"],
                        person_id,
                    ),
                )
        return self.person(person_id)

    def remove_person(self, person_id: str) -> bool:
        """Delete a person, their access and their saved Garmin session."""
        if person_id == SERVER_PERSON:
            return False
        with self._write() as db:
            gone = db.execute("DELETE FROM person WHERE id = ?", (person_id,)).rowcount == 1
        if gone and os.path.isdir(self.person_dir(person_id)):
            # Raises when files stay behind: whoever removes a person must know.
            shutil.rmtree(self.person_dir(person_id))
        return gone

    def person_dir(self, person_id: str) -> str:
        return os.path.join(self._dir, "people", person_id)

    # --- Garmin sessions ----------------------------------------------------

    def save_session(self, person_id: str, session: str) -> None:
        """Encrypt and store a person's Garmin session (never the password)."""
        nonce = os.urandom(12)
        sealed = nonce + AESGCM(self._sealing_key).encrypt(
            nonce, session.encode("utf-8"), person_id.encode("utf-8")
        )
        with self._write():
            # In a transaction, so a removal by another process comes before or
            # after. A refresh under way must not bring a removed person back.
            if self.person(person_id) is None:
                return
            directory = self.person_dir(person_id)
            os.makedirs(directory, mode=0o700, exist_ok=True)
            path = os.path.join(directory, "garmin-session")
            temporary = f"{path}.{secrets.token_hex(8)}"
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(sealed)
            os.replace(temporary, path)

    def load_session(self, person_id: str) -> str | None:
        try:
            with open(os.path.join(self.person_dir(person_id), "garmin-session"), "rb") as handle:
                sealed = handle.read()
        except FileNotFoundError:
            return None
        try:
            return (
                AESGCM(self._sealing_key)
                .decrypt(sealed[:12], sealed[12:], person_id.encode("utf-8"))
                .decode("utf-8")
            )
        except (InvalidTag, ValueError):
            return None

    # --- Invitations --------------------------------------------------------

    def create_invitation(
        self, label: str, can_write: bool, days: int = 7, person_id: str | None = None
    ) -> tuple[str, str]:
        """(id, code). With person_id the code opens that person's existing
        Garmin session; without, its holder signs in to Garmin."""
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(20))
        invitation_id = secrets.token_hex(8)
        now = self.now()
        with self._write() as db:
            db.execute(
                "INSERT INTO invitation (id, code_hash, label, person_id, can_write, created_at, "
                "expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (invitation_id, _hash(code), label, person_id, can_write, now, now + days * 86400),
            )
        return invitation_id, "-".join(code[i : i + 5] for i in range(0, 20, 5))

    def find_invitation(self, code: str) -> sqlite3.Row | None:
        return self._one(
            "SELECT * FROM invitation WHERE code_hash = ? AND used_at IS NULL AND expires_at > ?",
            _hash(normalize_code(code)),
            self.now(),
        )

    @staticmethod
    def _use_invitation(db, invitation_id: str, now: int) -> sqlite3.Row | None:
        used = db.execute(
            "UPDATE invitation SET used_at = ? WHERE id = ? AND used_at IS NULL AND expires_at > ?",
            (now, invitation_id, now),
        ).rowcount
        if used != 1:
            return None
        return db.execute("SELECT * FROM invitation WHERE id = ?", (invitation_id,)).fetchone()

    def use_invitation(self, invitation_id: str) -> sqlite3.Row | None:
        with self._write() as db:
            return self._use_invitation(db, invitation_id, self.now())

    def open_invitations(self) -> list[sqlite3.Row]:
        return self._all(
            "SELECT * FROM invitation WHERE used_at IS NULL AND expires_at > ? ORDER BY rowid",
            self.now(),
        )

    def withdraw_invitation(self, invitation_id: str) -> bool:
        with self._write() as db:
            return (
                db.execute(
                    "DELETE FROM invitation WHERE id = ? AND used_at IS NULL", (invitation_id,)
                ).rowcount
                == 1
            )

    # --- OAuth clients ------------------------------------------------------

    def client_secret(self, client_id: str) -> str:
        """Derived, so there is no list of client secrets to steal."""
        return hmac.new(self._client_key, client_id.encode(), "sha256").hexdigest()

    def add_client(self, client_id: str, metadata: dict) -> None:
        """Registrations that never led to a connection make room for new ones.

        One that did stays, also after a revocation: apps keep their client id
        and use it to connect again.
        """
        now = self.now()
        with self._write() as db:
            db.execute(
                "DELETE FROM client WHERE connected = 0 AND (created_at < ? OR id IN ("
                "SELECT id FROM client WHERE connected = 0 ORDER BY rowid DESC LIMIT -1 OFFSET ?))",
                (now - UNUSED_CLIENT_SECONDS, MAX_UNUSED_CLIENTS - 1),
            )
            db.execute(
                "INSERT INTO client (id, metadata, created_at) VALUES (?, ?, ?)",
                (client_id, json.dumps(metadata), now),
            )

    def keep_client(self, client_id: str, metadata: dict) -> None:
        """Somebody signed in with this client: it stays from now on."""
        with self._write() as db:
            db.execute(
                "INSERT INTO client (id, metadata, created_at, connected) VALUES (?, ?, ?, 1) "
                "ON CONFLICT (id) DO UPDATE SET connected = 1",
                (client_id, json.dumps(metadata), self.now()),
            )

    def client(self, client_id: str) -> dict | None:
        row = self._one("SELECT metadata FROM client WHERE id = ?", client_id)
        return json.loads(row["metadata"]) if row else None

    # --- Grants and tokens --------------------------------------------------

    def create_oauth_grant(
        self, person_id: str, client_id: str, label: str, can_write: bool, resource: str
    ) -> tuple[str, str, str]:
        """(grant id, access token, refresh token)."""
        grant_id = secrets.token_hex(8)
        with self._write() as db:
            db.execute(
                "INSERT INTO access_grant (id, kind, person_id, client_id, label, can_write, "
                "created_at) VALUES (?, 'oauth', ?, ?, ?, ?, ?)",
                (grant_id, person_id, client_id, label, can_write, self.now()),
            )
            access, refresh = self._issue(db, grant_id, resource)
        return grant_id, access, refresh

    def _issue(
        self, db, grant_id: str, resource: str, parent: str | None = None
    ) -> tuple[str, str]:
        now = self.now()
        db.execute("DELETE FROM token WHERE expires_at < ?", (now,))
        issued = []
        for kind, seconds in (("access", ACCESS_TOKEN_SECONDS), ("refresh", REFRESH_TOKEN_SECONDS)):
            value = secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO token (hash, grant_id, kind, resource, expires_at, parent) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_hash(value), grant_id, kind, resource, now + seconds, parent),
            )
            issued.append(value)
        return issued[0], issued[1]

    def token(self, value: str, kind: str, resource: str) -> sqlite3.Row | None:
        """A live token for this server, joined with its grant."""
        return self._one(
            "SELECT token.*, person_id, client_id, can_write "
            "FROM token JOIN access_grant ON access_grant.id = token.grant_id "
            "WHERE hash = ? AND token.kind = ? AND resource = ? AND token.expires_at > ?",
            _hash(value),
            kind,
            resource,
            self.now(),
        )

    def rotate(self, refresh_token: str, resource: str) -> tuple[str, str] | None:
        """Swap a refresh token for a new pair.

        A token that was already swapped is either a client repeating itself
        (allowed for a short while) or a stolen copy: then the whole
        connection ends, because it is unknown which of the two is genuine.
        The same when two answers to one token are both used further on: a
        client that repeated itself goes on with only one of them.
        """
        now = self.now()
        reused = False
        with self._write() as db:
            row = db.execute(
                "SELECT * FROM token WHERE hash = ? AND kind = 'refresh' AND resource = ? "
                "AND expires_at > ?",
                (_hash(refresh_token), resource, now),
            ).fetchone()
            if row is None:
                return None
            forked = db.execute(
                "SELECT 1 FROM token WHERE grant_id = ? AND kind = 'refresh' AND parent = ? "
                "AND hash != ? AND used_at IS NOT NULL",
                (row["grant_id"], row["parent"], row["hash"]),
            ).fetchone()
            late = row["used_at"] is not None and now - row["used_at"] > REFRESH_GRACE_SECONDS
            if forked or late:
                db.execute("DELETE FROM access_grant WHERE id = ?", (row["grant_id"],))
                reused = True
            elif row["used_at"] is None:
                db.execute("UPDATE token SET used_at = ? WHERE hash = ?", (now, row["hash"]))
            if not reused:
                return self._issue(db, row["grant_id"], resource, row["hash"])
        self.log("token_reused", "a used refresh token came back; the connection was ended")
        return None

    def create_address(
        self, person_id: str, label: str, can_write: bool, days: int | None = None
    ) -> tuple[str, str]:
        """(grant id, secret) of a personal connection address /mcp/<secret>."""
        grant_id, secret = secrets.token_hex(8), secrets.token_urlsafe(32)
        now = self.now()
        with self._write() as db:
            db.execute(
                "INSERT INTO access_grant (id, kind, person_id, label, can_write, secret_hash, "
                "created_at, expires_at) VALUES (?, 'address', ?, ?, ?, ?, ?, ?)",
                (
                    grant_id,
                    person_id,
                    label,
                    can_write,
                    _hash(secret),
                    now,
                    None if days is None else now + days * 86400,
                ),
            )
        return grant_id, secret

    def grant_for_token(self, value: str, resource: str) -> Grant | None:
        row = self.token(value, "access", resource)
        if row is None:
            return None
        self._touch(row["grant_id"])
        return Grant(row["person_id"], bool(row["can_write"]), row["grant_id"], row["client_id"])

    def grant_for_address(self, secret: str) -> Grant | None:
        row = self._one(
            "SELECT * FROM access_grant WHERE secret_hash = ? "
            "AND (expires_at IS NULL OR expires_at > ?)",
            _hash(secret),
            self.now(),
        )
        if row is None:
            return None
        self._touch(row["id"])
        return Grant(row["person_id"], bool(row["can_write"]), row["id"])

    def _touch(self, grant_id: str) -> None:
        """Note the last use, at most once a minute."""
        now = self.now()
        row = self._one("SELECT last_used_at FROM access_grant WHERE id = ?", grant_id)
        if row is not None and now - (row["last_used_at"] or 0) >= 60:
            with self._write() as db:
                db.execute("UPDATE access_grant SET last_used_at = ? WHERE id = ?", (now, grant_id))

    def grant(self, grant_id: str) -> sqlite3.Row | None:
        return next((row for row in self.grants() if row["id"] == grant_id), None)

    def grants(self) -> list[sqlite3.Row]:
        return self._all(
            "SELECT access_grant.*, person.label AS person_label FROM access_grant "
            "JOIN person ON person.id = person_id ORDER BY access_grant.rowid"
        )

    def set_rights(self, grant_id: str, can_write: bool) -> bool:
        with self._write() as db:
            return (
                db.execute(
                    "UPDATE access_grant SET can_write = ? WHERE id = ?", (can_write, grant_id)
                ).rowcount
                == 1
            )

    def revoke(self, grant_id: str) -> bool:
        """End one connection. Its tokens go with it."""
        with self._write() as db:
            return db.execute("DELETE FROM access_grant WHERE id = ?", (grant_id,)).rowcount == 1
