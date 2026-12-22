"""Settings of the access layer, read from the environment."""

import ipaddress
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from garmin_mcp import http_auth, local_files

STORE_KEY_MIN_LENGTH = 32
# Where an authorization code may be sent. Registration is open, so without
# this list a stranger's client could ask for codes at any address.
DEFAULT_REDIRECT_HOSTS = ("claude.ai", "claude.com", "chatgpt.com")
_TRUE = ("1", "true", "yes", "on")


@dataclass(frozen=True)
class AdminSettings:
    host: str
    port: int
    url: str

    @property
    def secure(self) -> bool:
        return self.url.startswith("https://")


@dataclass(frozen=True)
class AccessSettings:
    public_url: str
    store_dir: str
    store_key: str
    open_sign_in: bool = False
    redirect_hosts: tuple[str, ...] = DEFAULT_REDIRECT_HOSTS
    admin: AdminSettings | None = None

    @property
    def resource(self) -> str:
        """The audience of every token this server issues."""
        return f"{self.public_url}/mcp"

    @property
    def secure(self) -> bool:
        return self.public_url.startswith("https://")


def is_loopback_name(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def resolve_public_url(name: str = "GARMIN_MCP_PUBLIC_URL") -> str | None:
    """Read an origin that browsers and clients use, without a path."""
    raw = os.getenv(name, "").strip().rstrip("/")
    if not raw:
        return None
    parts = urlsplit(raw)
    if (
        not parts.hostname
        or parts.path
        or parts.query
        or parts.fragment
        or parts.username is not None
        or not (
            parts.scheme == "https"
            or (parts.scheme == "http" and is_loopback_name(parts.hostname))
        )
    ):
        raise ValueError(
            f"{name} must be an origin as people type it, "
            "https and without a path (for example https://garmin.example.com)"
        )
    return f"{parts.scheme}://{parts.netloc.lower()}"


def resolve_store_dir() -> str:
    raw = os.getenv("GARMIN_MCP_STORE_DIR", "").strip()
    return os.path.abspath(
        os.path.expanduser(raw) if raw else os.path.join(local_files.state_dir(), "access")
    )


def resolve_store_key() -> str:
    key = http_auth._read_env_or_file("GARMIN_MCP_STORE_KEY")
    if key is None:
        raise ValueError(
            "GARMIN_MCP_PUBLIC_URL needs GARMIN_MCP_STORE_KEY or "
            "GARMIN_MCP_STORE_KEY_FILE: the key that encrypts the Garmin "
            "sessions of people who sign in (generate one with `openssl rand -hex 32`)"
        )
    if len(key) < STORE_KEY_MIN_LENGTH:
        raise ValueError(
            f"GARMIN_MCP_STORE_KEY must be at least {STORE_KEY_MIN_LENGTH} characters "
            "(generate one with `openssl rand -hex 32`)"
        )
    return key


def resolve_admin(public_url: str) -> AdminSettings | None:
    """The address of the admin pages, or None when they are off."""
    listen = os.getenv("GARMIN_MCP_ADMIN_LISTEN", "").strip()
    if not listen:
        return None
    parts = urlsplit(f"//{listen}")
    try:
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    if not host or not port or parts.path or parts.username is not None:
        raise ValueError(
            "GARMIN_MCP_ADMIN_LISTEN must be an address and port, for example 127.0.0.1:8001"
        )
    url = resolve_public_url("GARMIN_MCP_ADMIN_URL")
    if url is None:
        if not is_loopback_name(host):
            raise ValueError(
                "GARMIN_MCP_ADMIN_LISTEN needs GARMIN_MCP_ADMIN_URL: the https origin "
                "you open the admin pages at (for example https://garmin-admin.example.com)"
            )
        url = f"http://{parts.netloc.lower()}"
    if url == public_url:
        raise ValueError(
            "GARMIN_MCP_ADMIN_URL must differ from GARMIN_MCP_PUBLIC_URL: the admin pages "
            "have an address of their own, so they can stay off the internet"
        )
    return AdminSettings(host, port, url)


def load_settings() -> AccessSettings | None:
    """The settings, or None when the access layer is off."""
    public_url = resolve_public_url()
    if public_url is None:
        return None
    extra = tuple(h.lower() for h in http_auth._split_list("GARMIN_MCP_OAUTH_REDIRECT_HOSTS"))
    for host in extra:
        if "/" in host or "*" in host or ":" in host:
            raise ValueError(
                f"GARMIN_MCP_OAUTH_REDIRECT_HOSTS: {host!r} is not a host name "
                "(expected e.g. app.example.com, no scheme, port, path or wildcard)"
            )
    return AccessSettings(
        public_url=public_url,
        store_dir=resolve_store_dir(),
        store_key=resolve_store_key(),
        open_sign_in=os.getenv("GARMIN_MCP_OPEN_SIGN_IN", "").strip().lower() in _TRUE,
        redirect_hosts=DEFAULT_REDIRECT_HOSTS + extra,
        admin=resolve_admin(public_url),
    )
