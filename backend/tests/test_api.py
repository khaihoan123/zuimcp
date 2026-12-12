import json
import ssl

import pytest
from fastapi.testclient import TestClient
from imap_tools.errors import MailboxLoginError

from api import connections
from core.security import decrypt_credentials
from main import app
from models import AuditLog, Connection
from tests.conftest import make_connection, make_session_cookie, make_user

client = TestClient(app)


def logged_in(user_id: str, expired: bool = False) -> TestClient:
    """A client carrying `user_id`'s session cookie, like their browser would."""
    return TestClient(app, cookies=make_session_cookie(user_id, expired=expired))

NEW_ACCOUNT = {
    "display_name": "Work",
    "host": "imap.example.com",
    "port": 993,
    "email": "me@example.com",
    "password": "app-password",
    "smtp_host": "smtp.example.com",
    "smtp_port": 587,
}


class FakeMailBox:
    def __init__(self, *args, **kwargs):
        pass

    def login(self, *args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSMTP(FakeMailBox):
    def secure(self):
        pass


@pytest.fixture
def fake_mail_servers(monkeypatch):
    monkeypatch.setattr(connections, "ensure_public_host", lambda host, port: None)
    monkeypatch.setattr(connections, "PublicMailBox", FakeMailBox)
    monkeypatch.setattr(connections, "PublicSMTP", FakeSMTP)


# --- authentication --------------------------------------------------------


def test_requires_login():
    assert client.get("/api/connections").status_code == 401


def test_expired_session_is_rejected():
    user = make_user("alice")
    assert logged_in(user, expired=True).get("/api/connections").status_code == 401


def test_unknown_session_is_rejected():
    forged = TestClient(app, cookies={"better-auth.session_token": "forged.signature"})
    assert forged.get("/api/connections").status_code == 401


# --- ownership -------------------------------------------------------------


def test_lists_only_own_connections():
    alice = make_user("alice")
    bob = make_user("bob")
    make_connection(alice, name="Alice")
    make_connection(bob, name="Bob")

    res = logged_in(alice).get("/api/connections")

    assert res.status_code == 200
    assert [c["display_name"] for c in res.json()] == ["Alice"]


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("PATCH", "/api/connections/{id}", {"display_name": "pwned"}),
        ("PATCH", "/api/connections/{id}/permissions", {"permissions": {"email.send": True}}),
        ("DELETE", "/api/connections/{id}", None),
    ],
)
def test_cannot_modify_another_users_connection(db, method, path, body):
    alice = make_user("alice")
    bob = make_user("bob")
    bob_conn = make_connection(bob, name="Bob")

    res = logged_in(alice).request(method, path.format(id=bob_conn), json=body)

    assert res.status_code == 404
    connection = db.get(Connection, bob_conn)
    assert connection.display_name == "Bob"
    assert not any(p.allowed for p in connection.permissions)


def test_unknown_capability_is_rejected():
    alice = make_user("alice")
    conn = make_connection(alice)

    res = logged_in(alice).patch(
        f"/api/connections/{conn}/permissions",
        json={"permissions": {"email.delete_everything": True}},
    )

    assert res.status_code == 400


# --- creating a connection -------------------------------------------------


def test_new_connection_grants_nothing_and_encrypts_credentials(db, fake_mail_servers):
    alice = make_user("alice")

    res = logged_in(alice).post("/api/connections/imap", json=NEW_ACCOUNT)

    assert res.status_code == 201
    assert not any(p["allowed"] for p in res.json()["permissions"])
    stored = db.get(Connection, res.json()["id"])
    assert "app-password" not in stored.credentials_encrypted
    assert json.loads(decrypt_credentials(stored.credentials_encrypted))["password"] == "app-password"


def test_private_mail_host_is_refused_before_connecting(monkeypatch):
    def must_not_connect(*args, **kwargs):
        raise AssertionError("connected to a private address")

    monkeypatch.setattr(connections, "PublicMailBox", must_not_connect)
    monkeypatch.setattr(connections, "PublicSMTP", must_not_connect)
    alice = make_user("alice")

    res = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, "host": "127.0.0.1"})

    assert res.status_code == 400
    assert "not a public address" in res.json()["detail"]


def test_connection_errors_do_not_leak_server_details(monkeypatch):
    class Unreachable(FakeMailBox):
        def login(self, *args):
            raise OSError("banner: PostgreSQL 17.2 on db:5432")

    monkeypatch.setattr(connections, "ensure_public_host", lambda host, port: None)
    monkeypatch.setattr(connections, "PublicMailBox", Unreachable)
    alice = make_user("alice")

    res = logged_in(alice).post("/api/connections/imap", json=NEW_ACCOUNT)

    assert res.status_code == 400
    assert "PostgreSQL" not in res.json()["detail"]


# --- the same mailbox twice -----------------------------------------------


def imap_rows(db, user_id):
    db.expire_all()
    return db.query(Connection).filter_by(user_id=user_id, service_type="imap").all()


@pytest.mark.parametrize("again", [
    {},
    {"email": "ME@Example.com", "host": "IMAP.example.com", "display_name": "Other name"},
])
def test_same_imap_mailbox_twice_is_refused(db, fake_mail_servers, again):
    alice = make_user("alice")
    client = logged_in(alice)
    assert client.post("/api/connections/imap", json=NEW_ACCOUNT).status_code == 201

    res = client.post("/api/connections/imap", json={**NEW_ACCOUNT, **again})

    assert res.status_code == 409
    assert res.json()["detail"] == "This mailbox is already connected as 'Work'."
    assert len(imap_rows(db, alice)) == 1


def test_duplicate_is_refused_before_logging_in(monkeypatch):
    alice = make_user("alice")
    make_connection(alice, name="Work")  # work@example.com on imap.example.com

    def must_not_connect(*args, **kwargs):
        raise AssertionError("logged in to check a duplicate")

    monkeypatch.setattr(connections, "ensure_public_host", lambda host, port: None)
    monkeypatch.setattr(connections, "PublicMailBox", must_not_connect)

    res = logged_in(alice).post(
        "/api/connections/imap", json={**NEW_ACCOUNT, "email": "work@example.com"}
    )

    assert res.status_code == 409


def test_same_address_on_another_server_or_for_another_user_is_allowed(db, fake_mail_servers):
    alice = make_user("alice")
    bob = make_user("bob")
    logged_in(alice).post("/api/connections/imap", json=NEW_ACCOUNT)

    other_server = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, "host": "imap.other.com"})
    other_user = logged_in(bob).post("/api/connections/imap", json=NEW_ACCOUNT)

    assert (other_server.status_code, other_user.status_code) == (201, 201)
    # Same address, different server: allowed, and reported so the dashboard can warn.
    assert other_server.json()["same_address_as"] == [imap_rows(db, alice)[0].id]
    assert other_user.json()["same_address_as"] == []


def test_unnamed_mailbox_is_named_after_its_address(fake_mail_servers):
    alice = make_user("alice")
    client = logged_in(alice)
    unnamed = {**NEW_ACCOUNT, "display_name": ""}

    first = client.post("/api/connections/imap", json=unnamed)
    # Same address on Google: the name says where it lives, so the two differ.
    second = client.post("/api/connections/imap", json={**unnamed, "host": "imap.gmail.com"})

    assert first.json()["display_name"] == NEW_ACCOUNT["email"]
    assert second.json()["display_name"] == f"{NEW_ACCOUNT['email']} (Google)"
    assert (first.json()["server"], second.json()["server"]) == ("imap.example.com", "Google")


def test_display_name_is_optional_and_trimmed(fake_mail_servers):
    alice = make_user("alice")
    body = {k: v for k, v in NEW_ACCOUNT.items() if k != "display_name"}

    unnamed = logged_in(alice).post("/api/connections/imap", json=body)
    named = logged_in(make_user("bob")).post("/api/connections/imap", json={**body, "display_name": "  Work  "})

    assert unnamed.status_code == 201 and unnamed.json()["display_name"] == NEW_ACCOUNT["email"]
    assert named.json()["display_name"] == "Work"


@pytest.mark.parametrize("host", ["imap.gmail.com", "imap.googlemail.com"])
def test_google_imap_for_a_connected_gmail_is_refused(db, fake_mail_servers, host):
    # IMAP on Google's own server is the same mailbox as the Gmail account.
    from tests.test_email_providers import make_gmail_connection

    alice = make_user("alice")
    make_gmail_connection(alice, address="Me@Example.com", name="Personal Gmail")

    res = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, "host": host})

    assert res.status_code == 409
    assert res.json()["detail"] == (
        "This address is already connected with Gmail as 'Personal Gmail'. "
        f"{host} is Google's own IMAP server, so it is the same mailbox. "
        "Keep using the Gmail one, or disconnect it first."
    )
    assert imap_rows(db, alice) == []


def test_other_imap_server_for_a_connected_gmail_is_allowed(db, fake_mail_servers):
    # E.g. the old cPanel mailbox during a move to Gmail: a different mailbox.
    from tests.test_email_providers import make_gmail_connection

    alice = make_user("alice")
    gmail_id = make_gmail_connection(alice, address="me@example.com")

    res = logged_in(alice).post("/api/connections/imap", json=NEW_ACCOUNT)  # imap.example.com

    assert res.status_code == 201
    assert res.json()["same_address_as"] == [gmail_id]


# --- audit log -------------------------------------------------------------


def test_audit_log_shows_only_own_entries(db):
    alice = make_user("alice")
    bob = make_user("bob")
    db.add_all(
        [
            AuditLog(user_id=alice, tool_name="email_list", status="success"),
            AuditLog(user_id=bob, tool_name="email_send", status="success"),
        ]
    )
    db.commit()

    res = logged_in(alice).get("/api/audit-log")

    assert res.status_code == 200
    assert [e["tool_name"] for e in res.json()] == ["email_list"]


def test_audit_log_filters_by_account_and_never_leaks_other_users(db):
    alice, bob = make_user("alice"), make_user("bob")
    work, home = make_connection(alice, "Work"), make_connection(alice, "Home")
    bobs = make_connection(bob, "Bob")
    db.add_all(
        [
            AuditLog(user_id=alice, tool_name="email_list", status="success", connection_id=work),
            AuditLog(user_id=alice, tool_name="email_send", status="success", connection_id=home),
            AuditLog(user_id=bob, tool_name="email_read", status="success", connection_id=bobs),
        ]
    )
    db.commit()

    assert [e["tool_name"] for e in logged_in(alice).get(f"/api/audit-log?connection_id={work}").json()] == [
        "email_list"
    ]
    assert logged_in(alice).get(f"/api/audit-log?connection_id={bobs}").json() == []


@pytest.mark.parametrize("limit, expected", [(-5, 1), (0, 1), (2, 2), (1000, 3)])
def test_audit_log_limit_is_clamped(db, limit, expected):
    alice = make_user("alice")
    db.add_all([AuditLog(user_id=alice, tool_name="email_list", status="success") for _ in range(3)])
    db.commit()

    res = logged_in(alice).get(f"/api/audit-log?limit={limit}")

    assert res.status_code == 200
    assert len(res.json()) == expected


# --- account identity --------------------------------------------------------


def test_list_shows_which_account_without_secrets():
    from tests.test_odoo import make_odoo_connection

    user = make_user("alice")
    make_connection(user, name="Work", granted=("email.read",))
    make_odoo_connection(user, name="Shop", granted=("odoo.read",))

    res = logged_in(user).get("/api/connections")
    assert res.status_code == 200
    by_name = {c["display_name"]: c for c in res.json()}
    assert by_name["Work"]["identity"] == "work@example.com"
    assert by_name["Shop"]["identity"] == "admin@example.com on odoo.example.com (database shop)"
    body = res.text
    for secret in ("secret", "api-key-123", "api_key", "password", "credentials"):
        assert secret not in body


# --- editing a saved login -------------------------------------------------

EDIT_IMAP = {"host": "imap.example.com", "port": 993, "smtp_host": "smtp.example.com", "smtp_port": 587}


def stored_creds(db, connection_id):
    db.expire_all()
    return json.loads(decrypt_credentials(db.get(Connection, connection_id).credentials_encrypted))


def test_list_includes_settings_for_the_edit_form_without_secrets(db):
    alice = make_user("alice")
    make_connection(alice)

    item = logged_in(alice).get("/api/connections").json()[0]

    assert item["settings"] == {"host": "imap.example.com", "port": 993, "email": "work@example.com",
                                "smtp_host": "imap.example.com", "smtp_port": 587,
                                # Not saved on this older account: filled in from the ports.
                                "security": "ssl", "smtp_security": "starttls"}
    assert "secret" not in json.dumps(item)


# --- SMTP security (TLS from the start, or STARTTLS) ---------------------------


@pytest.fixture
def imap_calls(monkeypatch, fake_mail_servers):
    """The security each IMAP connection was opened with."""
    calls = []

    class RecordingMailBox(FakeMailBox):
        def __init__(self, host, port, security=None, **kwargs):
            calls.append((port, security))

    monkeypatch.setattr(connections, "PublicMailBox", RecordingMailBox)
    return calls


@pytest.mark.parametrize(("body", "expected"), [
    ({"port": 993}, "ssl"),
    ({"port": 143}, "starttls"),
    ({"port": 143, "security": "ssl"}, "ssl"),
])
def test_new_account_uses_and_saves_imap_security(db, imap_calls, body, expected):
    alice = make_user("alice")
    res = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, **body})

    assert res.status_code == 201
    assert imap_calls == [(body["port"], expected)]
    assert stored_creds(db, res.json()["id"])["security"] == expected
    assert res.json()["settings"]["security"] == expected


@pytest.fixture
def smtp_calls(monkeypatch, fake_mail_servers):
    """The security each SMTP connection was opened with."""
    calls = []

    class RecordingSMTP(FakeSMTP):
        def __init__(self, host, port, security=None, **kwargs):
            calls.append((port, security))

    monkeypatch.setattr(connections, "PublicSMTP", RecordingSMTP)
    return calls


@pytest.mark.parametrize(("body", "expected"), [
    ({"smtp_port": 465}, "ssl"),
    ({"smtp_port": 587}, "starttls"),
    ({"smtp_port": 2525, "smtp_security": "ssl"}, "ssl"),
    ({"smtp_port": 465, "smtp_security": "starttls"}, "starttls"),
])
def test_new_account_uses_and_saves_smtp_security(db, smtp_calls, body, expected):
    alice = make_user("alice")
    res = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, **body})

    assert res.status_code == 201
    assert smtp_calls == [(body["smtp_port"], expected)]
    assert stored_creds(db, res.json()["id"])["smtp_security"] == expected
    assert res.json()["settings"]["smtp_security"] == expected


@pytest.mark.parametrize("field", ["security", "smtp_security"])
def test_there_is_no_unencrypted_option(db, fake_mail_servers, field):
    alice = make_user("alice")
    res = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, field: "none"})
    assert res.status_code == 422


def test_editing_smtp_security_is_logged(db, smtp_calls):
    alice = make_user("alice")
    cid = make_connection(alice)  # older account: no smtp_security saved, port 587

    res = logged_in(alice).put(f"/api/connections/{cid}/imap",
                               json={**EDIT_IMAP, "smtp_port": 465, "smtp_security": "ssl"})

    assert res.status_code == 200
    assert smtp_calls == [(465, "ssl")]
    assert stored_creds(db, cid)["smtp_security"] == "ssl"
    detail = db.query(AuditLog).filter(AuditLog.action == "account.login_updated").one().detail
    assert "SMTP security starttls → ssl" in detail
    # IMAP security wasn't saved on this older account and didn't change.
    assert "IMAP security" not in detail


def test_new_password_fixes_an_account_whose_login_was_refused(db, fake_mail_servers):
    alice = make_user("alice")
    cid = make_connection(alice, status="needs_reauth")

    res = logged_in(alice).put(f"/api/connections/{cid}/imap", json={**EDIT_IMAP, "password": "new-pass"})

    assert res.status_code == 200
    assert res.json()["status"] == "active"
    creds = stored_creds(db, cid)
    assert creds["password"] == "new-pass" and creds["smtp_host"] == "smtp.example.com"
    assert creds["email"] == "work@example.com"


def test_blank_password_keeps_the_saved_one_and_disabled_stays_disabled(db, fake_mail_servers):
    alice = make_user("alice")
    cid = make_connection(alice, status="disabled")

    res = logged_in(alice).put(f"/api/connections/{cid}/imap", json={**EDIT_IMAP, "port": 1993})

    assert res.status_code == 200
    assert res.json()["status"] == "disabled"
    assert stored_creds(db, cid)["password"] == "secret"
    assert stored_creds(db, cid)["port"] == 1993


def test_refused_new_login_is_not_saved(db, monkeypatch):
    class Refused(FakeMailBox):
        def login(self, *args):
            raise connections.MailboxLoginError("NO", "OK")

    monkeypatch.setattr(connections, "ensure_public_host", lambda host, port: None)
    monkeypatch.setattr(connections, "PublicMailBox", Refused)
    alice = make_user("alice")
    cid = make_connection(alice, status="needs_reauth")

    res = logged_in(alice).put(f"/api/connections/{cid}/imap", json={**EDIT_IMAP, "password": "wrong"})

    assert res.status_code == 400
    assert stored_creds(db, cid)["password"] == "secret"
    assert db.get(Connection, cid).status == "needs_reauth"


def test_cannot_edit_another_users_account_or_the_wrong_type(db, fake_mail_servers):
    alice, bob = make_user("alice"), make_user("bob")
    cid = make_connection(alice)

    assert logged_in(bob).put(f"/api/connections/{cid}/imap", json=EDIT_IMAP).status_code == 404
    res = logged_in(alice).put(f"/api/connections/{cid}/odoo",
                               json={"url": "https://x.example.com", "database": "d", "login": "l"})
    assert res.status_code == 400


# --- auto-detecting the security -----------------------------------------------


@pytest.fixture
def servers(monkeypatch, fake_mail_servers):
    """Fake IMAP/SMTP servers that only accept the given security, recording
    every attempt as (protocol, security)."""
    state = {"imap": "ssl", "smtp": "ssl", "imap_error": ssl.SSLError("wrong version number"),
             "smtp_error": ssl.SSLError("wrong version number"), "login_ok": True, "tried": []}

    class Box(FakeMailBox):
        def __init__(self, host, port, security=None, **kw):
            state["tried"].append(("imap", security))
            if security != state["imap"]:
                raise state["imap_error"]

        def login(self, *args):
            if not state["login_ok"]:
                raise MailboxLoginError(("NO", [b"bad credentials"]), "OK")
            return self

    class Smtp(FakeSMTP):
        def __init__(self, host, port, security=None, **kw):
            self.security = security
            state["tried"].append(("smtp", security))

        def secure(self):
            if self.security != state["smtp"]:
                raise state["smtp_error"]

        def close(self):
            pass

        def login(self, *args):
            pass

    monkeypatch.setattr(connections, "PublicMailBox", Box)
    monkeypatch.setattr(connections, "PublicSMTP", Smtp)
    return state


def test_security_is_detected_and_saved(db, servers):
    # Unusual setup: IMAP on 143 but TLS from the start, SMTP on 465 but STARTTLS.
    servers["imap"], servers["smtp"] = "ssl", "starttls"
    alice = make_user("alice")

    res = logged_in(alice).post("/api/connections/imap", json={**NEW_ACCOUNT, "port": 143, "smtp_port": 465})

    assert res.status_code == 201
    # The port's usual method first, then the other.
    assert servers["tried"] == [("imap", "starttls"), ("imap", "ssl"), ("smtp", "ssl"), ("smtp", "starttls")]
    creds = stored_creds(db, res.json()["id"])
    assert (creds["security"], creds["smtp_security"]) == ("ssl", "starttls")


def test_usual_method_needs_one_try(db, servers):
    servers["imap"], servers["smtp"] = "ssl", "starttls"
    res = logged_in(make_user("alice")).post("/api/connections/imap", json=NEW_ACCOUNT)  # 993, 587

    assert res.status_code == 201
    assert servers["tried"] == [("imap", "ssl"), ("smtp", "starttls")]


def test_chosen_security_is_not_second_guessed(db, servers):
    servers["imap"] = "ssl"
    res = logged_in(make_user("alice")).post("/api/connections/imap",
                                             json={**NEW_ACCOUNT, "security": "starttls"})

    assert res.status_code == 400
    assert servers["tried"] == [("imap", "starttls")]


def test_bad_certificate_is_not_retried(db, servers):
    servers["imap"] = "starttls"  # so the first try (ssl, port 993) fails...
    servers["imap_error"] = ssl.SSLCertVerificationError("hostname mismatch")  # ...on the certificate

    res = logged_in(make_user("alice")).post("/api/connections/imap", json=NEW_ACCOUNT)

    assert res.status_code == 400
    assert "certificate" in res.json()["detail"]
    assert servers["tried"] == [("imap", "ssl")]


def test_wrong_password_is_not_retried(db, servers):
    servers["login_ok"] = False

    res = logged_in(make_user("alice")).post("/api/connections/imap", json=NEW_ACCOUNT)

    assert res.status_code == 400
    assert res.json()["detail"] == "IMAP login failed — check the email and password"
    assert servers["tried"] == [("imap", "ssl")]


def test_neither_method_connects(db, servers):
    servers["imap"] = "nothing works"

    res = logged_in(make_user("alice")).post("/api/connections/imap", json=NEW_ACCOUNT)

    assert res.status_code == 400
    assert res.json()["detail"] == "Could not connect to the IMAP server — check the host and port"
    assert servers["tried"] == [("imap", "ssl"), ("imap", "starttls")]
