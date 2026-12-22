"""The older ways in next to OAuth, personal addresses, and the settings."""

import json
import os

import pytest

import garmin_mcp
from garmin_mcp import local_files
from garmin_mcp.access import accounts, cli, garmin_login
from garmin_mcp.access.store import REFRESH_TOKEN_SECONDS, Grant, Store
from tests.unit.access.conftest import KEY, URL, FakeGarmin

SECRET = "c0ffee-url-secret-0123456789abcdef"
TOKEN = "shared-token-0123456789"


def test_url_secret_works_as_before(make_server):
    server = make_server(GARMIN_MCP_URL_SECRET=SECRET)
    assert server.whose(path=f"/{SECRET}/mcp") == "profile server"
    assert "delete_gear" in server.tools(path=f"/{SECRET}/mcp")
    # Clients look here first; a 404 tells them there is nothing to sign in to.
    for path in (
        f"/.well-known/oauth-protected-resource/{SECRET}/mcp",
        f"/{SECRET}/.well-known/oauth-protected-resource",
        f"/{SECRET}/.well-known/oauth-authorization-server",
        f"/{SECRET}/authorize",
        f"/{SECRET}x/mcp",
        "/",
        "/admin",
    ):
        assert server.http.get(path).status_code == 404, path
    assert server.rpc("tools/list").status_code == 401


def test_shared_token_works_as_before(make_server):
    server = make_server(GARMIN_MCP_HTTP_TOKEN=TOKEN)
    assert server.whose(token=TOKEN) == "profile server"
    assert server.rpc("tools/list", token=TOKEN + "x").status_code == 401


def test_both_together_still_need_both(make_server):
    server = make_server(GARMIN_MCP_HTTP_TOKEN=TOKEN, GARMIN_MCP_URL_SECRET=SECRET)
    assert server.whose(token=TOKEN, path=f"/{SECRET}/mcp") == "profile server"
    assert server.rpc("tools/list", token=TOKEN).status_code == 401
    assert server.rpc("tools/list", path=f"/{SECRET}/mcp").status_code == 401


def test_personal_address(server):
    grant, secret = server.store.create_address("server", "Watch", can_write=False)
    path = f"/mcp/{secret}"
    assert server.whose(path=path) == "profile server"
    assert "delete_gear" not in server.tools(path=path)
    assert server.store.grants()[0]["last_used_at"]
    server.store.revoke(grant)
    assert server.rpc("tools/list", path=path).status_code == 404
    _, old = server.store.create_address("server", "Old", True, days=0)
    assert server.rpc("tools/list", path=f"/mcp/{old}").status_code == 404


def test_personal_address_reaches_its_own_person_only(server):
    server.connect("anna@example.test")
    anna = next(p["id"] for p in server.store.people() if p["id"] != "server")
    _, secret = server.store.create_address(anna, "Anna's app", True)
    assert server.whose(path=f"/mcp/{secret}") == "profile 101"


def test_guessing_addresses_is_throttled(server, auth_log):
    statuses = [
        server.rpc("tools/list", path=f"/mcp/{'x' * 20}{number}").status_code
        for number in range(12)
    ]
    assert statuses == [404] * 10 + [429] * 2
    lines = [r.getMessage() for r in auth_log.records if r.name == "garmin_mcp.http_auth"]
    assert lines and not any("xxxx" in line for line in lines)


def test_removed_person_is_gone_with_session_and_files(server, tmp_path):
    token = server.connect("anna@example.test")["access_token"]
    anna = next(p["id"] for p in server.store.people() if p["id"] != "server")
    assert server.whose(token=token) == "profile 101"
    assert server.store.remove_person(anna)
    assert server.rpc("tools/list", token=token).status_code == 401
    assert not (tmp_path / "access" / "people" / anna).exists()
    # A token refresh that was under way does not bring the session back.
    server.store.save_session(anna, "{}")
    assert server.store.load_session(anna) is None
    assert not server.store.remove_person("server")


def test_files_of_other_people_are_out_of_reach(server, tmp_path):
    token = accounts.use_grant(Grant("abc", True))
    try:
        root = local_files.allowed_root()
        assert root == os.path.realpath(tmp_path / "access" / "people" / "abc" / "downloads")
        with pytest.raises(ValueError):
            local_files.check_dir(local_files.default_download_dir())
    finally:
        accounts.release(token)
    assert local_files.allowed_root() == os.path.realpath(local_files.default_download_dir())


def test_call_without_a_person_reaches_no_account():
    with pytest.raises(PermissionError):
        accounts.PersonClient(None).get_full_name


def test_refreshed_garmin_tokens_are_stored_encrypted(server):
    server.connect("anna@example.test")
    anna = next(p["id"] for p in server.store.people() if p["id"] != "server")
    garmin = FakeGarmin()
    garmin.client.profile = 999
    accounts.save_on_refresh(garmin, lambda s: server.store.save_session(anna, s))
    garmin.client.dump(garmin.client._tokenstore_path)
    assert json.loads(server.store.load_session(anna))["profile"] == 999


def test_session_file_is_bound_to_key_and_person(tmp_path):
    store = Store(str(tmp_path), KEY)
    first = store.admit("1", "a@example.test", None, True)["id"]
    second = store.admit("2", "b@example.test", None, True)["id"]
    store.save_session(first, "one")
    store.save_session(second, "two")
    os.replace(
        os.path.join(store.person_dir(first), "garmin-session"),
        os.path.join(store.person_dir(second), "garmin-session"),
    )
    assert store.load_session(second) is None
    assert Store(str(tmp_path), KEY + "x").load_session(second) is None


def test_refresh_token_lifetime_slides(tmp_path):
    now = [1_000_000]
    store = Store(str(tmp_path), KEY, clock=lambda: now[0])
    store.add_client("c", {})
    _, _, refresh = store.create_oauth_grant("server", "c", "App", True, "r")
    now[0] += REFRESH_TOKEN_SECONDS - 1
    _, refresh = store.rotate(refresh, "r")
    now[0] += REFRESH_TOKEN_SECONDS + 1
    assert store.rotate(refresh, "r") is None


@pytest.mark.parametrize(
    "env",
    [
        {"GARMIN_MCP_PUBLIC_URL": "http://garmin.example.test"},
        {"GARMIN_MCP_PUBLIC_URL": "https://garmin.example.test/mcp"},
        {"GARMIN_MCP_PUBLIC_URL": "garmin.example.test"},
        {"GARMIN_MCP_STORE_KEY": ""},
        {"GARMIN_MCP_STORE_KEY": "short"},
        {"GARMIN_MCP_TRANSPORT": "sse"},
        {"GARMIN_MCP_OAUTH_REDIRECT_HOSTS": "*.example.test"},
    ],
)
def test_bad_settings_stop_the_server(make_server, env):
    with pytest.raises(SystemExit):
        make_server(**env)


def test_off_by_default(make_server, tmp_path):
    server_env = {"GARMIN_MCP_PUBLIC_URL": "", "GARMIN_MCP_URL_SECRET": SECRET}
    import garmin_mcp as package

    built = {}
    for name, value in ({"GARMIN_MCP_TRANSPORT": "streamable-http"} | server_env).items():
        os.environ[name] = value
    try:
        original = package.FastMCP.run
        package.FastMCP.run = lambda self, **_kw: built.update(app=self.streamable_http_app())
        package.main()
    finally:
        package.FastMCP.run = original
        for name in ("GARMIN_MCP_TRANSPORT", *server_env):
            os.environ.pop(name, None)
    assert type(built["app"]).__name__ == "UrlSecretGate"
    assert not (tmp_path / "access").exists()


def test_command_line(server, capsys):
    assert cli.main(["invite", "--label", "Anna"]) == 0
    code = next(
        line.split()[-1] for line in capsys.readouterr().out.splitlines() if "code" in line
    )
    token = server.connect("anna@example.test", invitation=code)["access_token"]
    grant = server.store.grants()[0]["id"]
    assert cli.main(["rights", grant, "read"]) == 0
    assert "delete_gear" not in server.tools(token=token)
    assert cli.main(["address", "--label", "Watch", "--read-only"]) == 0
    address = capsys.readouterr().out.splitlines()[1]
    assert address.startswith(f"{URL}/mcp/")
    assert server.whose(path=address.removeprefix(URL)) == "profile server"
    assert cli.main(["list"]) == 0
    listing = capsys.readouterr().out
    assert "Anna" in listing and "read only" in listing
    assert cli.main(["revoke", grant]) == 0
    assert server.rpc("tools/list", token=token).status_code == 401
    assert cli.main(["revoke", grant]) == 1
    assert cli.main(["log"]) == 0
    assert cli.main(["invite", "--label", "x", "--person", "nobody"]) == 1


def test_sign_in_uses_library_methods_that_exist():
    """The made-up Garmin above must not hide a renamed method."""
    from garminconnect import Garmin

    real = Garmin()
    for name in ("_load_profile_and_settings", "resume_login", "login"):
        assert callable(getattr(real, name)), name
    for name in ("login", "dump", "dumps", "connectapi"):
        assert callable(getattr(real.client, name)), name
    assert hasattr(real.client, "_tokenstore_path")
    assert garmin_login.Garmin is Garmin and garmin_mcp is not None


def test_library_saves_a_refreshed_token_through_our_store(tmp_path):
    from garminconnect import Garmin

    store = Store(str(tmp_path), KEY)
    person = store.admit("1", "a@example.test", None, True)["id"]
    garmin = Garmin()
    accounts.save_on_refresh(garmin, lambda s: store.save_session(person, s))
    garmin.client.loads(json.dumps({"di_token": "t", "di_refresh_token": "r", "di_client_id": "c"}))
    garmin.client._persist_tokens()
    assert json.loads(store.load_session(person))["di_refresh_token"] == "r"
