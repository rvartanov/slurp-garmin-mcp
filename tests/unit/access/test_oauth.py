"""Signing in with OAuth: discovery, admission, tokens."""

from urllib.parse import parse_qs, urlsplit

import pytest

from garmin_mcp.access import accounts, provider, store
from tests.unit.access.conftest import ACCOUNTS, CALLBACK, URL, FakeGarminClient, code_of


def test_discovery_leads_from_the_401_to_the_endpoints(server):
    refused = server.rpc("tools/list")
    assert refused.status_code == 401
    challenge = refused.headers["www-authenticate"]
    assert f'resource_metadata="{URL}/.well-known/oauth-protected-resource/mcp"' in challenge
    resource = server.http.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == f"{URL}/mcp"
    assert resource["authorization_servers"] == [URL]
    metadata = server.http.get("/.well-known/oauth-authorization-server").json()
    assert metadata["issuer"] == URL
    assert metadata["code_challenge_methods_supported"] == ["S256"]
    assert metadata["registration_endpoint"] == f"{URL}/register"


@pytest.mark.parametrize("method", ["none", "client_secret_post", "client_secret_basic"])
def test_connect_with_an_invitation(server, method):
    _, invitation = server.store.create_invitation("Anna", True)
    registered = server.register(token_endpoint_auth_method=method).json()
    client_id, path = server.open_page(client_id=registered["client_id"])
    answer = server.submit(
        path,
        invitation=invitation.lower().replace("-", " "),
        email="anna@example.test",
        password="anna-password",
        access="write",
    )
    location = urlsplit(answer.headers["location"])
    query = parse_qs(location.query)
    assert f"{location.scheme}://{location.netloc}{location.path}" == CALLBACK
    assert query["state"] == ["st4te"]
    assert query["iss"] == [URL]

    if method != "none":
        assert server.token(client_id, query["code"][0]).status_code == 401
    extra = {"client_secret": registered["client_secret"]} if method == "client_secret_post" else {}
    if method == "client_secret_basic":
        server.http.auth = (client_id, registered["client_secret"])
    tokens = server.token(client_id, query["code"][0], **extra)
    server.http.auth = None
    assert tokens.status_code == 200, tokens.text
    assert tokens.json()["scope"] == "garmin:read garmin:write"
    assert server.whose(token=tokens.json()["access_token"]) == "profile 101"


def test_garmin_code_step(server):
    _, invitation = server.store.create_invitation("M", True)
    client_id, path = server.open_page()
    page = server.submit(
        path, invitation=invitation, email="mfa@example.test", password="mfa-password"
    )
    assert page.status_code == 200 and 'name="code"' in page.text
    wrong = server.submit(path, code="000000")
    assert wrong.status_code == 400 and 'role="alert"' in wrong.text
    answer = server.submit(path, code="123 456")
    assert server.token(client_id, code_of(answer)).status_code == 200


def test_too_many_wrong_garmin_codes_end_the_sign_in(server):
    _, invitation = server.store.create_invitation("M", True)
    _, path = server.open_page()
    server.submit(path, invitation=invitation, email="mfa@example.test", password="mfa-password")
    answers = [server.submit(path, code="000000").status_code for _ in range(5)]
    assert answers == [400, 400, 400, 400, 410]
    assert server.submit(path, code="123456").status_code == 410


def test_without_invitation_garmin_is_never_asked(server):
    _, path = server.open_page()
    answer = server.submit(path, email="anna@example.test", password="anna-password")
    assert answer.status_code == 400
    assert FakeGarminClient.logins == []


def test_stranger_and_wrong_password_get_the_same_answer(server):
    server.connect("anna@example.test")
    _, path = server.open_page()
    known = server.submit(path, email="anna@example.test", password="wrong")
    stranger = server.submit(path, email="ben@example.test", password="wrong")
    assert known.status_code == stranger.status_code == 400
    assert known.text.replace("anna@", "ben@") == stranger.text


def test_used_expired_and_made_up_invitations_are_refused(server):
    _, used = server.store.create_invitation("Anna", True)
    server.connect("anna@example.test", invitation=used)
    _, expired = server.store.create_invitation("Ben", True, days=0)
    FakeGarminClient.logins.clear()
    for code in (used, expired, "AAAAA-BBBBB-CCCCC-DDDDD"):
        _, path = server.open_page()
        answer = server.submit(
            path, invitation=code, email="ben@example.test", password="ben-password"
        )
        assert answer.status_code == 400, code
    assert FakeGarminClient.logins == []


def test_known_person_connects_a_second_app_without_invitation(server):
    server.connect("anna@example.test")
    client_id, path = server.open_page()
    answer = server.submit(path, email="Anna@Example.test ", password="anna-password")
    # The made-up Garmin knows the exact address only.
    assert answer.status_code == 400
    answer = server.submit(path, email="anna@example.test", password="anna-password")
    assert server.token(client_id, code_of(answer)).status_code == 200
    assert len(server.store.people()) == 2  # the server's own account and Anna


def test_open_sign_in_is_an_explicit_setting(make_server):
    server = make_server(GARMIN_MCP_OPEN_SIGN_IN="true")
    client_id, path = server.open_page()
    answer = server.submit(path, email="ben@example.test", password="ben-password")
    assert server.token(client_id, code_of(answer)).status_code == 200


def test_invitation_for_the_servers_own_account_needs_no_garmin_sign_in(server):
    _, invitation = server.store.create_invitation("My phone", True, person_id="server")
    client_id, path = server.open_page()
    answer = server.submit(path, invitation=invitation, access="read")
    tokens = server.token(client_id, code_of(answer)).json()
    assert tokens["scope"] == "garmin:read"
    assert server.whose(token=tokens["access_token"]) == "profile server"
    assert FakeGarminClient.logins == []


def test_nobody_sees_another_persons_garmin(server):
    anna, ben = server.connect("anna@example.test"), server.connect("ben@example.test")
    for _ in range(2):
        assert server.whose(token=anna["access_token"]) == "profile 101"
        assert server.whose(token=ben["access_token"]) == "profile 102"


def test_read_only_connection_cannot_write(server):
    token = server.connect(access="read")["access_token"]
    tools = server.tools(token=token)
    assert "get_full_name" in tools and "delete_gear" not in tools
    error, text = server.call("delete_gear", {"gear_uuid": "x", "confirm": True}, token=token)
    assert error and "may only read" in text


def test_read_only_invitation_caps_the_choice(server):
    _, invitation = server.store.create_invitation("Anna", False)
    assert server.connect(access="write", invitation=invitation)["scope"] == "garmin:read"


def test_client_that_asks_for_reading_gets_no_write_choice(server):
    client_id = server.register(scope="garmin:read").json()["client_id"]
    _, answer = server.start(client_id=client_id)
    path = urlsplit(answer.headers["location"]).path
    assert 'value="write"' not in server.http.get(path).text
    _, invitation = server.store.create_invitation("x", True, person_id="server")
    answer = server.submit(path, invitation=invitation, access="write")
    assert server.token(client_id, code_of(answer)).json()["scope"] == "garmin:read"


def test_rights_and_revocation_count_at_once(server):
    phone, laptop = server.connect(access="read"), server.connect(access="read")
    first, _ = [row["id"] for row in server.store.grants()]
    server.store.set_rights(first, True)
    assert "delete_gear" in server.tools(token=phone["access_token"])
    server.store.revoke(first)
    assert server.rpc("tools/list", token=phone["access_token"]).status_code == 401
    assert server.refresh(phone["client_id"], phone["refresh_token"]).status_code != 200
    assert server.tools(token=laptop["access_token"])


def test_client_can_revoke_itself(server):
    tokens = server.connect()
    server.http.post(
        "/revoke",
        data={
            "token": tokens["refresh_token"],
            "token_type_hint": "refresh_token",
            "client_id": tokens["client_id"],
            "client_secret": "",
        },
    )
    assert server.rpc("tools/list", token=tokens["access_token"]).status_code == 401


def test_expired_token_and_token_of_another_server(make_server):
    server = make_server()
    tokens = server.connect()
    real = server.store._clock
    # The server has its own store object on the same file: age the row instead.
    with server.store._write() as db:
        db.execute("UPDATE token SET expires_at = ? WHERE kind = 'access'", (int(real()) - 1,))
    refused = server.rpc("tools/list", token=tokens["access_token"])
    assert refused.status_code == 401 and "invalid_token" in refused.headers["www-authenticate"]
    renewed = server.refresh(tokens["client_id"], tokens["refresh_token"]).json()
    assert server.tools(token=renewed["access_token"])

    moved = make_server(GARMIN_MCP_PUBLIC_URL="https://other.example.test")
    moved.http.base_url = "https://other.example.test"
    assert moved.rpc("tools/list", token=renewed["access_token"]).status_code == 401


def test_refresh_token_is_not_an_access_token(server):
    tokens = server.connect()
    assert server.rpc("tools/list", token=tokens["refresh_token"]).status_code == 401


def test_repeated_refresh_is_fine_but_a_late_one_ends_the_connection(server):
    tokens = server.connect()
    first = server.refresh(tokens["client_id"], tokens["refresh_token"])
    again = server.refresh(tokens["client_id"], tokens["refresh_token"])
    assert first.status_code == again.status_code == 200
    with server.store._write() as db:
        db.execute("UPDATE token SET used_at = used_at - 61 WHERE used_at IS NOT NULL")
    assert server.refresh(tokens["client_id"], tokens["refresh_token"]).status_code == 400
    assert server.rpc("tools/list", token=again.json()["access_token"]).status_code == 401


def test_refresh_token_belongs_to_one_client(server):
    tokens = server.connect()
    other = server.register().json()["client_id"]
    assert server.refresh(other, tokens["refresh_token"]).status_code == 400
    assert server.tools(token=tokens["access_token"])


def test_code_works_once_with_the_right_verifier_and_client(server):
    _, invitation = server.store.create_invitation("x", True, person_id="server")
    client_id, path = server.open_page()
    code = code_of(server.submit(path, invitation=invitation))
    other = server.register().json()["client_id"]
    assert server.token(other, code).status_code == 400
    assert server.token(client_id, code, code_verifier="w" * 64).status_code == 400
    assert server.token(client_id, code, redirect_uri="https://claude.ai/x").status_code == 400
    tokens = server.token(client_id, code)
    assert tokens.status_code == 200
    # Coming back with the code ends what it gave.
    assert server.token(client_id, code).status_code == 400
    assert server.rpc("tools/list", token=tokens.json()["access_token"]).status_code == 401


@pytest.mark.parametrize(
    "uri",
    [
        "https://evil.example.test/cb",
        "http://claude.ai/cb",
        "https://claude.ai.evil.example.test/cb",
        "https://claude.ai@evil.example.test/cb",
        "javascript:alert(1)",
        "myapp://cb",
    ],
)
def test_codes_only_go_to_allowed_addresses(server, uri):
    assert server.register(redirect_uris=[CALLBACK, uri]).status_code == 400


def test_loopback_and_configured_redirect_hosts(make_server):
    server = make_server(GARMIN_MCP_OAUTH_REDIRECT_HOSTS="app.example.test")
    for uri in ("http://127.0.0.1:5173/cb", "http://localhost/cb", "https://app.example.test/cb"):
        assert server.register(redirect_uris=[uri]).status_code == 201


def test_foreign_resource_and_missing_pkce_are_refused(server):
    _, answer = server.start(resource="https://other.example.test/mcp")
    location = answer.headers["location"]
    assert location.startswith(CALLBACK) and "error=invalid_request" in location
    assert parse_qs(urlsplit(location).query)["iss"] == [URL]
    _, answer = server.start(code_challenge=None)
    assert "error=invalid_request" in answer.headers["location"]


def test_cancel_goes_back_without_a_code(server):
    _, path = server.open_page()
    query = parse_qs(urlsplit(server.submit(path, action="cancel").headers["location"]).query)
    assert query["error"] == ["access_denied"] and "code" not in query


def test_sign_in_belongs_to_one_browser(server):
    _, invitation = server.store.create_invitation("x", True, person_id="server")
    _, path = server.open_page()
    cross_site = server.http.post(
        path, data={"invitation": invitation}, headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert cross_site.status_code == 410
    server.new_browser()
    assert server.http.get(path).status_code == 410
    assert server.submit(path, invitation=invitation).status_code == 410


def test_failed_sign_ins_are_throttled(server, auth_log):
    server.connect("anna@example.test")
    server.connect("ben@example.test")
    FakeGarminClient.logins.clear()
    statuses = []
    for _ in range(7):
        _, path = server.open_page()
        statuses.append(
            server.submit(path, email="anna@example.test", password="wrong").status_code
        )
    # Five per Garmin account, so Garmin does not lock it.
    assert statuses == [400] * 5 + [429] * 2
    assert len(FakeGarminClient.logins) == 5
    for _ in range(5):
        _, path = server.open_page()
        server.submit(path, invitation="AAAAA")
    _, path = server.open_page()
    blocked = server.submit(path, email="ben@example.test", password="ben-password")
    assert blocked.status_code == 429
    assert "HTTP auth failed from 203.0.113.5: wrong sign-in" in auth_log.text
    # Connected apps are not affected.
    assert server.http.get("/healthz").status_code == 200


def test_registration_is_limited(server):
    statuses = [server.register().status_code for _ in range(31)]
    assert statuses == [201] * 30 + [429]


def test_page_headers_and_languages(server):
    _, answer = server.start(client_id=server.register(client_name="<b>x</b>").json()["client_id"])
    path = urlsplit(answer.headers["location"]).path
    page = server.http.get(path, headers={"Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8"})
    assert '<html lang="nl">' in page.text and "Uitnodigingscode" in page.text
    assert "<b>x</b>" not in page.text and "claude.ai" in page.text
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "form-action 'self' https://claude.ai" in policy
    assert page.headers["cache-control"] == "no-store"
    assert "script" not in page.text
    cookie = page.headers["set-cookie"].lower()
    assert "__host-" in cookie and "httponly" in cookie and "secure" in cookie
    for name in ("tokens.css", "base.css", "app.css"):
        assert server.http.get(f"/assets/{name}").status_code == 200
    assert server.http.get("/assets/..%2f__init__.py").status_code == 404


def test_nothing_secret_is_stored_or_logged(server, tmp_path, capsys, caplog):
    _, invitation = server.store.create_invitation("Anna", True)
    tokens = server.connect(invitation=invitation)
    _, path = server.open_page()
    server.submit(path, email="anna@example.test", password="hunter2")
    stored = b"".join(p.read_bytes() for p in (tmp_path / "access").rglob("*") if p.is_file())
    output = capsys.readouterr()
    logged = (output.out + output.err + caplog.text).encode()
    events = "".join(row["detail"] for row in server.store.events()).encode()
    secrets = [
        tokens["access_token"],
        tokens["refresh_token"],
        invitation,
        invitation.replace("-", ""),
        ACCOUNTS["anna@example.test"][0],
        "hunter2",
        "di_token",
    ]
    for secret in secrets:
        assert secret.encode() not in stored + logged + events
    assert b"anna@example.test" not in logged + events
    for path in (tmp_path / "access").rglob("*"):
        assert path.stat().st_mode & 0o077 == 0, path


def test_a_flood_of_sign_ins_keeps_nobody_out(server, monkeypatch):
    monkeypatch.setattr(provider, "MAX_PENDING", 3)
    _, invitation = server.store.create_invitation("x", True, person_id="server")
    client_id, path = server.open_page()
    for _ in range(5):
        assert "/signin/" in server.start(client_id=client_id)[1].headers["location"]
    assert server.token(client_id, code_of(server.submit(path, invitation=invitation))).is_success


def test_start_of_a_sign_in_is_limited_in_size_and_number(server):
    client_id, _ = server.start()
    assert server.start(client_id=client_id, state="x" * 9000)[1].status_code == 414
    statuses = [server.start(client_id=client_id)[1].status_code for _ in range(60)]
    assert statuses == [302] * 59 + [429]


def test_registration_keeps_only_what_it_needs(server):
    assert server.register(scope="admin " * 50 + "garmin:read").json()["scope"] == "garmin:read"
    assert server.register(redirect_uris=[CALLBACK + "?" + "x" * 2000]).status_code == 400
    assert server.register(grant_types=["authorization_code"] * 2000).status_code == 400


def test_registration_survives_a_revocation_but_unused_ones_make_room(server, monkeypatch):
    monkeypatch.setattr(store, "MAX_UNUSED_CLIENTS", 2)
    connected = server.connect()["client_id"]
    server.store.revoke(server.store.grants()[0]["id"])
    unused = [server.register().json()["client_id"] for _ in range(3)]
    assert server.store.client(connected)
    assert [bool(server.store.client(c)) for c in unused] == [False, True, True]
    with server.store._write() as db:
        db.execute("UPDATE client SET created_at = 0")
    server.register()
    assert server.store.client(connected) and not server.store.client(unused[2])


def test_two_answers_to_one_refresh_token_cannot_both_go_on(server):
    tokens = server.connect()
    one = server.refresh(tokens["client_id"], tokens["refresh_token"]).json()
    two = server.refresh(tokens["client_id"], tokens["refresh_token"]).json()
    going_on = server.refresh(tokens["client_id"], two["refresh_token"])
    assert going_on.status_code == 200
    assert server.refresh(tokens["client_id"], one["refresh_token"]).status_code == 400
    assert server.rpc("tools/list", token=going_on.json()["access_token"]).status_code == 401


def test_link_checker_does_not_claim_the_page(server):
    _, answer = server.start()
    path = urlsplit(answer.headers["location"]).path
    assert "set-cookie" not in server.http.head(path).headers
    server.new_browser()
    assert server.http.get(path).status_code == 200


def test_garmin_trouble_counts_against_the_address_only(server, monkeypatch):
    server.connect()
    monkeypatch.setattr(FakeGarminClient, "login", _garmin_is_down)
    statuses = []
    for _ in range(11):
        _, path = server.open_page()
        statuses.append(server.submit(path, email="anna@example.test", password="x").status_code)
    assert statuses == [502] * 10 + [429]


def _garmin_is_down(*_args, **_kwargs):
    raise ConnectionError


def test_unknown_client_address_locks_nobody_out(server):
    server.http._transport.client = ("127.0.0.1", 50000)
    for _ in range(11):
        _, path = server.open_page()
        assert server.submit(path, invitation="AAAAA").status_code == 400


def test_short_web_session_is_refused_and_keeps_the_invitation(server, monkeypatch):
    _, invitation = server.store.create_invitation("Anna", True)
    monkeypatch.setattr(FakeGarminClient, "dumps", lambda _self: "{}")
    init = FakeGarminClient.__init__
    monkeypatch.setattr(
        FakeGarminClient, "__init__", lambda self: (init(self), setattr(self, "di_token", None))[0]
    )
    _, path = server.open_page()
    answer = server.submit(
        path, invitation=invitation, email="anna@example.test", password="anna-password"
    )
    assert answer.status_code == 502
    assert len(server.store.open_invitations()) == 1


def test_browser_clients_may_read_the_metadata(server):
    preflight = server.http.options(
        "/.well-known/oauth-authorization-server",
        headers={
            "Origin": "https://inspector.example.test",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "MCP-Protocol-Version",
        },
    )
    assert preflight.status_code == 200


def test_an_older_garmin_client_does_not_overwrite_a_new_sign_in(server):
    server.connect("anna@example.test")
    anna = next(p["id"] for p in server.store.people() if p["id"] != "server")
    people = accounts.People(server.store, None, None)
    late = people._saver(anna)
    people.signed_in(anna, "new")
    late("old")
    assert server.store.load_session(anna) == "new"
    people._saver(anna)("newer")
    assert server.store.load_session(anna) == "newer"


def test_shared_address_does_not_stop_new_connections(server):
    server.http._transport.client = ("127.0.0.1", 50000)
    client_id = server.register().json()["client_id"]
    assert {server.start(client_id=client_id)[1].status_code for _ in range(61)} == {302}
    assert {server.register().status_code for _ in range(31)} == {201}


def test_client_may_ask_for_other_scopes_than_it_registered(server):
    client_id = server.register(scope="garmin:read openid").json()["client_id"]
    for scope in ("garmin:read offline_access", "openid profile"):
        answer = server.start(client_id=client_id, scope=scope)[1]
        assert "/signin/" in answer.headers["location"]


def test_registration_flood_does_not_break_a_sign_in_under_way(server, monkeypatch):
    monkeypatch.setattr(store, "MAX_UNUSED_CLIENTS", 2)
    _, invitation = server.store.create_invitation("x", True, person_id="server")
    client_id, path = server.open_page()
    for _ in range(3):
        server.register()
    assert server.store.client(client_id) is None
    code = code_of(server.submit(path, invitation=invitation))
    assert server.token(client_id, code).status_code == 200
