"""Signing in to Garmin from a web form, without a token store."""

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectTooManyRequestsError,
)


class NoLastingSession(Exception):
    """Garmin gave a short web session only; it cannot be kept."""


def start(email: str, password: str, is_cn: bool):
    """(garmin, state). ``state`` is None, or what ``finish`` needs when Garmin
    asks for a verification code. Blocks for up to a minute."""
    garmin = Garmin(email=email, password=password, is_cn=is_cn, return_on_mfa=True)
    # On the client directly: Garmin.login() without a token store falls back
    # to $GARMINTOKENS, the server's own account.
    status, state = garmin.client.login(email, password, return_on_mfa=True)
    garmin.password = None
    if status == "needs_mfa":
        return garmin, state
    garmin._load_profile_and_settings()
    _check(garmin)
    return garmin, None


def finish(garmin, state, code: str) -> None:
    garmin.resume_login(state, code)
    _check(garmin)


def _check(garmin) -> None:
    if not garmin.client.di_token:
        raise NoLastingSession


def error_key(exc: Exception) -> str:
    """The text on the page for a failed attempt."""
    if isinstance(exc, GarminConnectAuthenticationError):
        return "error_login"
    if isinstance(exc, GarminConnectTooManyRequestsError):
        return "error_busy"
    return "error_garmin"
