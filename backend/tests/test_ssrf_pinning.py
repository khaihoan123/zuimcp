"""DNS rebinding: Odoo requests must go to the exact address the SSRF guard
checked, not to whatever a second DNS lookup returns."""

import socket
import ssl

import httpx
import pytest

from core import net
from services.odoo import client as odoo_client
from core.net import pin_to_address


def fake_dns(monkeypatch, *addresses):
    monkeypatch.setitem(net.config, "ALLOW_PRIVATE_MAIL_HOSTS", False)
    monkeypatch.setattr(
        net.socket, "getaddrinfo",
        lambda host, port, proto=0: [(socket.AF_INET, socket.SOCK_STREAM, proto, "", (a, port)) for a in addresses],
    )


def test_guard_returns_the_checked_address(monkeypatch):
    fake_dns(monkeypatch, "93.184.216.34")
    assert net.ensure_public_host("odoo.example.com", 443) == "93.184.216.34"


def test_guard_still_refuses_any_private_answer(monkeypatch):
    fake_dns(monkeypatch, "93.184.216.34", "10.0.0.5")
    with pytest.raises(net.UnsafeHostError):
        net.ensure_public_host("odoo.example.com", 443)


@pytest.mark.parametrize("url, address, expected_url, expected_host", [
    ("https://odoo.example.com", "93.184.216.34", "https://93.184.216.34", "odoo.example.com"),
    ("https://odoo.example.com:8443/jsonrpc", "93.184.216.34", "https://93.184.216.34:8443/jsonrpc",
     "odoo.example.com:8443"),
    ("https://odoo.example.com/jsonrpc", "2606:2800:220:1::1", "https://[2606:2800:220:1::1]/jsonrpc",
     "odoo.example.com"),
])
def test_pin_to_address(url, address, expected_url, expected_host):
    pinned_url, headers, extensions = pin_to_address(url, address, {"X-Odoo-Database": "shop"})
    assert pinned_url == expected_url
    assert headers == {"X-Odoo-Database": "shop", "Host": expected_host}
    assert extensions == {"sni_hostname": "odoo.example.com"}


def test_no_pinning_when_private_hosts_are_allowed():
    assert pin_to_address("https://odoo.lan", None, None) == ("https://odoo.lan", {}, {})


def test_odoo_request_connects_to_the_checked_address(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": True})

    monkeypatch.setattr(net, "ensure_public_host", lambda host, port, what="": "93.184.216.34")
    monkeypatch.setattr(odoo_client, "TRANSPORT", httpx.MockTransport(handler))

    odoo_client._post("https://odoo.example.com/jsonrpc", {"x": 1})

    request = seen[0]
    assert request.url.host == "93.184.216.34"
    assert request.headers["host"] == "odoo.example.com"
    assert request.extensions["sni_hostname"] == "odoo.example.com"


# --- SMTP on port 465 (TLS from the start) vs 587 (STARTTLS) ----------------


class _FakeContext:
    def __init__(self):
        self.wrapped = []

    def wrap_socket(self, sock, server_hostname):
        self.wrapped.append((sock, server_hostname))
        return ("tls", sock)


def _smtp(monkeypatch, port):
    """A PublicSMTP for `port` that hasn't connected (empty host), plus the
    fake TLS context its socket would be wrapped with."""
    context = _FakeContext()
    monkeypatch.setattr(net, "connect_public", lambda host, port, timeout, check_public: "sock")
    monkeypatch.setattr(net, "tls_context", lambda: context)
    return net.PublicSMTP("", port), context


def test_smtp_465_is_tls_from_the_first_byte(monkeypatch):
    smtp, context = _smtp(monkeypatch, 465)
    assert smtp._get_socket("smtp.gmail.com", 465, 5) == ("tls", "sock")
    # The certificate is checked against the hostname, not the pinned address.
    assert context.wrapped == [("sock", "smtp.gmail.com")]


def test_smtp_587_starts_plain_for_starttls(monkeypatch):
    smtp, context = _smtp(monkeypatch, 587)
    assert smtp._get_socket("smtp.gmail.com", 587, 5) == "sock"
    assert context.wrapped == []


@pytest.mark.parametrize(("port", "starttls_calls"), [(465, 0), (587, 1), (25, 1)])
def test_smtp_secure_only_upgrades_plain_connections(monkeypatch, port, starttls_calls):
    smtp, _ = _smtp(monkeypatch, port)
    calls = []
    monkeypatch.setattr(smtp, "starttls", lambda **kw: calls.append(kw))
    smtp.secure()
    assert len(calls) == starttls_calls


# --- IMAP on port 993 (TLS from the start) vs 143 (STARTTLS) -------------------


@pytest.fixture
def imap_events(monkeypatch):
    """Fake IMAP connections (PublicMailBox connects as soon as it's made),
    recording how each was opened."""
    events = []

    class FakeTlsIMAP:
        def __init__(self, host, port, *, ssl_context, timeout, check_public):
            events.append(("tls", host, port, check_public, ssl_context))

    class FakePlainIMAP:
        def __init__(self, host, port, *, timeout, check_public):
            events.append(("plain", host, port, check_public))

        def starttls(self, context):
            events.append(("starttls", context))

    monkeypatch.setattr(net, "_PublicIMAP4_SSL", FakeTlsIMAP)
    monkeypatch.setattr(net, "_PublicIMAP4", FakePlainIMAP)
    return events


@pytest.mark.parametrize(("port", "security", "first"), [
    (993, None, "tls"), (143, None, "plain"), (143, "ssl", "tls"), (993, "starttls", "plain"),
])
def test_imap_security_follows_the_port_unless_chosen(imap_events, port, security, first):
    net.PublicMailBox("imap.example.com", port, security=security)
    assert imap_events[0][0] == first


def test_imap_starttls_upgrades_before_login(imap_events):
    """The plain connection is pinned to the checked address, and STARTTLS runs
    with the verifying context before the mailbox is handed back for login."""
    box = net.PublicMailBox("imap.example.com", 143)

    assert imap_events == [("plain", "imap.example.com", 143, True), ("starttls", box._ssl_context)]
    assert box._ssl_context.verify_mode == ssl.CERT_REQUIRED and box._ssl_context.check_hostname
