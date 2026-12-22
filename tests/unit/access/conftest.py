"""A whole server with the access layer on, and a made-up Garmin."""

import base64
import hashlib
import json
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from garminconnect import GarminConnectAuthenticationError
from mcp.server.fastmcp import FastMCP
from starlette.testclient import TestClient

import garmin_mcp
from garmin_mcp import http_auth
from garmin_mcp.access import accounts, garmin_login, web_routes
from garmin_mcp.access.store import Store

URL = "https://garmin.example.test"
KEY = "test-store-key-0123456789abcdef0123456789"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
)
# e-mail address: (password, profile id, needs a code)
ACCOUNTS = {
    "anna@example.test": ("anna-password", 101, False),
    "ben@example.test": ("ben-password", 102, False),
    "mfa@example.test": ("mfa-password", 103, True),
}


class FakeGarminClient:
    logins: list[str] = []

    def __init__(self):
        self.profile = None
        self.di_token = "x"
        self._tokenstore_path = None

    def login(self, email, password, return_on_mfa=False):
        assert return_on_mfa
        FakeGarminClient.logins.append(email)
        expected, profile, mfa = ACCOUNTS.get(email, (None, None, False))
        if password != expected:
            raise GarminConnectAuthenticationError("401 " + password)
        if mfa:
            return "needs_mfa", {"profile": profile}
        self.profile = profile
        return None, None

    def dumps(self):
        return json.dumps({"di_token": "x", "profile": self.profile})

    def connectapi(self, _path):
        return {"profileId": self.profile}


class FakeGarmin:
    def __init__(self, email=None, password=None, is_cn=False, return_on_mfa=False):
        self.password = password
        self.client = FakeGarminClient()

    def _load_profile_and_settings(self):
        pass

    def login(self, session):
        self.client.profile = json.loads(session)["profile"]

    def resume_login(self, state, code):
        if code != "123456":
            raise GarminConnectAuthenticationError("wrong code")
        self.client.profile = state["profile"]

    def get_full_name(self):
        return f"profile {self.client.profile}"

    def delete_gear(self, gear):
        return f"deleted by {self.client.profile}"


class Server:
    """The running app, and the steps a client and a person take."""

    def __init__(self, app, store_dir):
        self.http = TestClient(
            app, base_url=URL, follow_redirects=False, client=("203.0.113.5", 50000)
        )
        self.store = Store(str(store_dir), KEY)

    def new_browser(self):
        self.http.cookies.clear()

    def register(self, **changes):
        body = {
            "client_name": "Claude",
            "redirect_uris": [CALLBACK],
            "token_endpoint_auth_method": "none",
        } | changes
        return self.http.post("/register", json=body)

    def start(self, client_id=None, **changes):
        client_id = client_id or self.register().json()["client_id"]
        params = {
            "client_id": client_id,
            "redirect_uri": CALLBACK,
            "response_type": "code",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "state": "st4te",
            "resource": f"{URL}/mcp",
        } | changes
        answer = self.http.get("/authorize", params={k: v for k, v in params.items() if v})
        return client_id, answer

    def open_page(self, **changes):
        client_id, answer = self.start(**changes)
        assert answer.status_code == 302, answer.text
        path = urlsplit(answer.headers["location"]).path
        page = self.http.get(path)
        assert page.status_code == 200
        return client_id, path

    def submit(self, path, **fields):
        fields.setdefault("action", "connect")
        return self.http.post(path, data=fields, headers={"Sec-Fetch-Site": "same-origin"})

    def token(self, client_id, code, **changes):
        data = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": CALLBACK,
            "code_verifier": VERIFIER,
        } | changes
        return self.http.post("/token", data=data)

    def refresh(self, client_id, refresh_token):
        return self.http.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": refresh_token,
            },
        )

    def connect(self, email="anna@example.test", access="write", invitation=None, **changes):
        """The whole way from registration to tokens."""
        if invitation is None:
            _, invitation = self.store.create_invitation(email, True)
        client_id, path = self.open_page(**changes)
        answer = self.submit(
            path,
            invitation=invitation,
            email=email,
            password=ACCOUNTS[email][0],
            access=access,
        )
        tokens = self.token(client_id, code_of(answer))
        assert tokens.status_code == 200, tokens.text
        return {"client_id": client_id, **tokens.json()}

    def rpc(self, method, params=None, token=None, path="/mcp"):
        headers = {"Accept": "application/json, text/event-stream"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.http.post(
            path,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers=headers,
        )

    def tools(self, **kwargs):
        return {tool["name"] for tool in _result(self.rpc("tools/list", **kwargs))["tools"]}

    def call(self, name, arguments=None, **kwargs):
        """(is error, text) of a tool call."""
        result = _result(self.rpc("tools/call", {"name": name, "arguments": arguments or {}}, **kwargs))
        return result.get("isError", False), result["content"][0]["text"]

    def whose(self, **kwargs):
        """The Garmin account a request ends up at."""
        error, text = self.call("get_full_name", **kwargs)
        assert not error, text
        return json.loads(text)["full_name"]


def _result(response):
    assert response.status_code == 200, response.text
    data = re.search(r"^data: (.*)$", response.text, re.M)
    return json.loads(data.group(1) if data else response.text)["result"]


def code_of(answer):
    assert answer.status_code == 303, answer.text
    return parse_qs(urlsplit(answer.headers["location"]).query)["code"][0]


@pytest.fixture
def make_server(monkeypatch, tmp_path):
    for name in list(__import__("os").environ):
        if name.startswith("GARMIN"):
            monkeypatch.delenv(name)
    FakeGarminClient.logins = []
    server_account = FakeGarmin()
    server_account.client.profile = "server"
    monkeypatch.setattr(garmin_mcp, "init_api", lambda *_args: server_account)
    monkeypatch.setattr(garmin_login, "Garmin", FakeGarmin)
    monkeypatch.setattr(accounts, "Garmin", FakeGarmin)
    monkeypatch.setattr(web_routes, "asyncio", SimpleNamespace(sleep=_no_sleep))
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    entered = []

    def make(**env):
        settings = {
            "GARMIN_MCP_TRANSPORT": "streamable-http",
            "GARMIN_MCP_REQUIRE_AUTH": "true",
            "GARMIN_MCP_PUBLIC_URL": URL,
            "GARMIN_MCP_STORE_KEY": KEY,
        } | env
        for name, value in settings.items():
            monkeypatch.setenv(name, value)
        built = {}
        monkeypatch.setattr(
            FastMCP, "run", lambda self, **_kw: built.update(app=self.streamable_http_app())
        )
        garmin_mcp.main()
        server = Server(built["app"], tmp_path / "access")
        server.http.__enter__()
        entered.append(server)
        return server

    yield make
    for server in entered:
        server.http.__exit__(None, None, None)
        server.store.close()


async def _no_sleep(_seconds):
    pass


@pytest.fixture
def server(make_server):
    return make_server()


@pytest.fixture
def auth_log(caplog):
    """What the limiter writes to the journal."""
    logger = http_auth._stderr_logger()
    logger.addHandler(caplog.handler)
    yield caplog
    logger.removeHandler(caplog.handler)
