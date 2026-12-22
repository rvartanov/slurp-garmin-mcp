"""The admin pages: who gets in, what they change, and that they stay apart."""

import json
import re
import socket
import time
import urllib.request
from types import SimpleNamespace

import pytest
from garminconnect import GarminConnectConnectionError
from starlette.testclient import TestClient

import garmin_mcp
from garmin_mcp.access import accounts, admin, cli, settings
from garmin_mcp.access import store as store_module
from garmin_mcp.access.store import Store
from tests.unit.access.conftest import KEY, URL, FakeGarmin, FakeGarminClient

ADMIN = "https://admin.example.test"
PASSWORD = "correct horse battery"


class Admin:
    def __init__(self, app, web, server):
        self.http = TestClient(
            app, base_url=ADMIN, follow_redirects=False, client=("203.0.113.9", 50000)
        )
        self.web, self.server, self.store = web, server, server.store

    def sign_in(self, password=PASSWORD):
        return self.http.post("/signin", data={"password": password})

    @property
    def session(self):
        return next(iter(self.web._sessions.values()))

    def post(self, path, **fields):
        fields.setdefault("csrf", self.session.csrf)
        return self.http.post(path, data=fields)

    def stale(self):
        self.session.confirmed -= admin.FRESH_SECONDS + 1


@pytest.fixture
def make_admin(make_server, monkeypatch, tmp_path):
    monkeypatch.setattr(store_module, "SCRYPT_N", 2**10)
    monkeypatch.setenv("GARMINTOKENS", str(tmp_path / "tokens"))

    def make(password=PASSWORD, **env):
        served = {}
        monkeypatch.setattr(admin, "serve", lambda *args: served.update(args=args))
        server = make_server(
            GARMIN_MCP_ADMIN_LISTEN="127.0.0.1:8001",
            GARMIN_MCP_ADMIN_URL=ADMIN,
            GARMINTOKENS=str(tmp_path / "tokens"),
            **env,
        )
        if password:
            server.store.set_admin_password(password)
        web = admin.AdminWeb(*served["args"])
        return Admin(web.app(), web, server)

    return make


@pytest.fixture
def pages(make_admin):
    made = make_admin()
    assert made.sign_in().status_code == 303
    return made


PATHS = ["/", "/invite", "/garmin", "/log", "/connection/x", "/person/x"]


@pytest.mark.parametrize("path", PATHS)
def test_nothing_without_a_sign_in(make_admin, path):
    made = make_admin()
    for answer in (made.http.get(path), made.http.post(path, data={"action": "end"})):
        assert answer.status_code == 405 or answer.headers["location"] == "/signin"


@pytest.mark.parametrize("path", [*PATHS, "/signin"])
def test_the_public_address_does_not_know_these_pages(pages, path):
    cookies = dict(pages.http.cookies)
    answer = pages.server.http.get(path, cookies=cookies)
    assert answer.status_code == 404


def test_mcp_works_with_the_admin_pages_off(make_server, monkeypatch):
    monkeypatch.setattr(admin, "serve", lambda *_args: pytest.fail("must stay off"))
    server = make_server()
    assert server.tools(token=server.connect()["access_token"])


def test_only_its_own_name_is_answered(pages):
    for host in ("evil.example.test", "garmin.example.test", "admin.example.test:8001"):
        assert pages.http.get("/signin", headers={"Host": host}).status_code == 421


def test_wrong_password_and_lockout(make_admin):
    made = make_admin()
    statuses = [made.sign_in("wrong").status_code for _ in range(6)]
    assert statuses == [400] * 5 + [429]
    # Also with the right one: a guesser must not learn it.
    assert made.sign_in().status_code == 429
    made.http._transport.client = ("198.51.100.7", 1)
    assert made.sign_in().status_code == 303


def test_no_password_set_lets_nobody_in(make_admin):
    made = make_admin(password=None)
    assert "admin-password" in made.http.get("/signin").text
    assert made.sign_in("").status_code == 400


def test_a_new_password_ends_open_sessions(pages):
    assert pages.http.get("/").status_code == 200
    pages.store.set_admin_password("another password 1")
    assert pages.http.get("/").headers["location"] == "/signin"


def test_sessions_end(pages):
    pages.session.seen -= admin.IDLE_SECONDS + 1
    assert pages.http.get("/").status_code == 303
    pages.sign_in()
    pages.session.started -= admin.SESSION_SECONDS + 1
    assert pages.http.get("/").status_code == 303
    pages.sign_in()
    pages.post("/signout")
    assert not pages.web._sessions


def test_cookie_and_headers(make_admin):
    answer = make_admin().sign_in()
    cookie = answer.headers["set-cookie"].lower()
    for part in ("__host-", "httponly", "secure", "samesite=strict"):
        assert part in cookie


def test_overview_shows_state_and_connections(pages):
    tokens = pages.server.connect()
    pages.server.whose(token=tokens["access_token"])
    text = pages.http.get("/", headers={"Accept-Language": "nl"}).text
    assert "Slurp is ingelogd bij Garmin" in text and "Lezen en wijzigen" in text
    assert f"{URL}/mcp" in text and "Laatst gebruikt" in text
    for secret in (tokens["access_token"], tokens["refresh_token"]):
        assert secret not in text


def test_forged_requests_are_refused(pages):
    pages.server.connect()
    grant = pages.store.grants()[0]["id"]
    path = f"/connection/{grant}"
    assert pages.post(path, action="end", csrf="").status_code == 400
    forged = pages.http.post(
        path,
        data={"action": "end", "csrf": pages.session.csrf},
        headers={"Sec-Fetch-Site": "same-site"},
    )
    assert forged.status_code == 400
    assert pages.store.grant(grant)


def test_change_rights_and_end_a_connection_at_once(pages):
    token = pages.server.connect(access="read")["access_token"]
    other = pages.server.connect("ben@example.test")["access_token"]
    path = f"/connection/{pages.store.grants()[0]['id']}"
    pages.post(path, action="write")
    assert "delete_gear" in pages.server.tools(token=token)
    pages.post(path, action="read")
    assert "delete_gear" not in pages.server.tools(token=token)
    assert pages.post(path, action="end").status_code == 303
    assert pages.server.rpc("tools/list", token=token).status_code == 401
    assert pages.server.tools(token=other)


def test_a_change_needs_a_recent_password(pages):
    pages.server.connect()
    grant = pages.store.grants()[0]["id"]
    path = f"/connection/{grant}"
    pages.stale()
    asked = pages.post(path, action="end")
    assert asked.status_code == 200 and 'name="admin_password"' in asked.text
    assert 'name="action" value="end"' in asked.text
    assert pages.store.grant(grant)
    assert pages.post(path, action="end", admin_password="wrong").status_code == 400
    assert pages.store.grant(grant)
    assert pages.post(path, action="end", admin_password=PASSWORD).status_code == 303
    assert pages.store.grant(grant) is None


def test_invite_and_withdraw(pages):
    made = pages.post("/invite", label="Ben", kind="code", access="write", days="3")
    code = re.search(r"<code>((?:\w{5}-){3}\w{5})</code>", made.text).group(1)
    assert pages.server.connect("ben@example.test", invitation=code)["scope"].endswith("write")
    pages.post("/invite", label="Eve", kind="code", access="read", days="3")
    waiting = pages.store.open_invitations()[0]["id"]
    assert "Eve" in pages.http.get(f"/connection/{waiting}").text
    pages.post(f"/connection/{waiting}", action="end")
    assert not pages.store.open_invitations()


def test_personal_address(pages):
    made = pages.post(
        "/invite", label="Watch", kind="address", person="server", access="read", days=""
    )
    path = re.search(rf"<code>{URL}(/mcp/\S+)</code>", made.text).group(1)
    assert pages.server.whose(path=path) == "profile server"
    assert "delete_gear" not in pages.server.tools(path=path)


@pytest.mark.parametrize(
    "fields",
    [
        {"label": ""},
        {"days": "0"},
        {"days": "366"},
        {"days": ""},
        {"days": "²"},
        {"person": "nobody"},
        {"kind": "address"},
    ],
)
def test_wrong_invitations_are_explained(pages, fields):
    form = {"label": "x", "kind": "code", "access": "read", "days": "7"} | fields
    answer = pages.post("/invite", **form)
    assert answer.status_code == 400 and 'role="alert"' in answer.text
    assert not pages.store.open_invitations()


def test_remove_a_person(pages, tmp_path):
    token = pages.server.connect()["access_token"]
    person = pages.store.people()[1]["id"]
    assert (tmp_path / "access" / "people" / person).exists()
    pages.post(f"/person/{person}", action="remove")
    assert pages.server.rpc("tools/list", token=token).status_code == 401
    assert not (tmp_path / "access" / "people" / person).exists()
    pages.post("/person/server", action="remove")
    assert pages.store.person("server")


def test_renew_the_garmin_sign_in_with_a_code(pages, tmp_path, monkeypatch):
    token = pages.server.connect()["access_token"]
    pages.store.create_address("server", "x", False)
    _, secret = pages.store.create_address("server", "x", False)
    monkeypatch.setattr(
        FakeGarminClient,
        "dump",
        lambda self, path: (tmp_path / "tokens").write_text(self.dumps()),
        raising=False,
    )
    page = pages.post("/garmin", action="renew", email="mfa@example.test", password="mfa-password")
    assert 'name="code"' in page.text
    assert pages.post("/garmin", action="renew", code="000000").status_code == 400
    assert pages.post("/garmin", action="renew", code="123456").status_code == 303
    # At once, without a restart, and only for the server's own account.
    assert pages.server.whose(path=f"/mcp/{secret}") == "profile 103"
    assert pages.server.whose(token=token) == "profile 101"
    assert json.loads((tmp_path / "tokens").read_text())["profile"] == 103
    assert (tmp_path / "tokens").stat().st_mode & 0o077 == 0


def test_failed_renewal_keeps_the_old_session(pages):
    _, secret = pages.store.create_address("server", "x", False)
    answer = pages.post("/garmin", action="renew", email="anna@example.test", password="wrong")
    assert answer.status_code == 400 and "wrong" not in answer.text
    assert pages.server.whose(path=f"/mcp/{secret}") == "profile server"


def test_old_client_no_longer_saves_after_a_renewal():
    pending = garmin_mcp._PendingGarminClient(timeout=5)
    saved = []
    old = SimpleNamespace(client=SimpleNamespace(dump=saved.append))
    pending.start(lambda: old)
    assert pending._ready.wait(5)
    go_on = pending.retire()
    old.client.dump("late")
    assert saved == []
    go_on()
    old.client.dump("again")
    assert saved == ["again"]
    pending.replace(SimpleNamespace(name="new"))
    assert pending.name == "new"


def test_health_notes_success_and_failure(server):
    people = accounts.People(server.store, None, None)
    health = people.health("server")
    garmin = FakeGarmin()
    garmin.broken = lambda error: (_ for _ in ()).throw(error)
    watched = accounts._Watched(garmin, health)
    with pytest.raises(ValueError, match="date"):
        watched.broken(ValueError("date"))
    assert health.last_error is None
    with pytest.raises(GarminConnectConnectionError):
        watched.broken(GarminConnectConnectionError("secret"))
    assert health.error == "GarminConnectConnectionError" and health.last_success is None
    watched.client.connectapi("/x")
    assert health.last_success >= health.last_error


def test_log_has_no_secrets(pages):
    made = pages.post("/invite", label="<b>Ben</b>", kind="code", access="read", days="3")
    code = re.search(r"<code>((?:\w{5}-){3}\w{5})</code>", made.text).group(1)
    pages.sign_in("hunter2")
    text = pages.http.get("/log").text
    assert "&lt;b&gt;Ben" in text and "<b>Ben" not in text
    assert code not in text and "hunter2" not in text and PASSWORD not in text
    stored = pages.store.admin_password()
    assert PASSWORD not in stored and stored.startswith("scrypt:")


@pytest.mark.parametrize(
    ("listen", "url"),
    [
        ("8001", None),
        ("127.0.0.1", None),
        ("0.0.0.0:8001", None),
        ("127.0.0.1:99999", None),
        ("127.0.0.1:8001", URL),
        ("127.0.0.1:8001", "http://admin.example.test"),
    ],
)
def test_wrong_settings_stop_the_server(monkeypatch, listen, url):
    monkeypatch.setenv("GARMIN_MCP_ADMIN_LISTEN", listen)
    if url:
        monkeypatch.setenv("GARMIN_MCP_ADMIN_URL", url)
    else:
        monkeypatch.delenv("GARMIN_MCP_ADMIN_URL", raising=False)
    with pytest.raises(ValueError, match="GARMIN_MCP_ADMIN"):
        settings.resolve_admin(URL)


def test_password_command(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("GARMIN_MCP_PUBLIC_URL", URL)
    monkeypatch.setenv("GARMIN_MCP_STORE_KEY", KEY)
    monkeypatch.setenv("GARMIN_MCP_STORE_DIR", str(tmp_path))
    for typed, result in (
        (["short", "short"], 1),
        ([PASSWORD, "other"], 1),
        ([PASSWORD, PASSWORD], 0),
    ):
        answers = iter(typed)
        monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt, a=answers: next(a))
        assert cli.main(["admin-password"]) == result
    store = Store(str(tmp_path), KEY)
    assert store.check_admin_password(PASSWORD)
    assert PASSWORD not in capsys.readouterr().out
    store.close()


def test_serves_on_its_own_port(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    store = Store(str(tmp_path), KEY)
    config = settings.AccessSettings(
        URL, str(tmp_path), KEY, admin=settings.AdminSettings("127.0.0.1", port, f"http://127.0.0.1:{port}")
    )
    admin.serve(store, config, accounts.People(store, None, None), "1", False)
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/signin", timeout=2) as page:
                assert page.status == 200
            break
        except OSError:
            time.sleep(0.1)
    else:
        pytest.fail("not served")
    with pytest.raises(OSError, match="ddress"):
        admin.serve(store, config, accounts.People(store, None, None), "1", False)




def test_a_renewal_that_cannot_be_saved_leaves_the_old_client_as_it_was(server, monkeypatch):
    saved = []
    old = FakeGarmin()
    old.client.dump = saved.append
    pending = garmin_mcp._PendingGarminClient(timeout=5).start(lambda: old)
    assert pending._ready.wait(5)
    people = accounts.People(server.store, pending, None)
    fresh = FakeGarmin()

    def full(_path):
        raise OSError("disk full")

    fresh.client.dump = full
    with pytest.raises(OSError, match="disk full"):
        people.renew_server_account(fresh)
    old.client.dump("x")
    assert saved == ["x"] and pending._client is old
