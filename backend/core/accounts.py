"""Picking which connected account an MCP tool call acts on.

Every service (email, Odoo, ...) goes through resolve_account(), so the
"which account?" rule is the same everywhere:

- `account` given: use exactly that account, or fail. Never fall back to another.
- `account` empty: allowed only when the user has ONE account for the
  service. With several, the call fails and lists the choices, so an agent can
  never silently act on (e.g. send from) an account it didn't name.

An account that needs reconnecting (status 'needs_reauth', e.g. a revoked
Gmail login) still counts here: it can't be used, but it must not make the
other one look like the only choice. Accounts the user paused (status
'disabled') don't count, but naming one says it is paused.

Either way the account must have the requested capability granted.
"""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from urllib.parse import urlsplit

from sqlalchemy import text

from core.db import SessionLocal
from core.security import decrypt_credentials

# Service family -> the connections.service_type values that belong to it.
# Outlook joins "email" here once its adapter exists.
SERVICE_TYPES: dict[str, tuple[str, ...]] = {
    "email": ("imap", "gmail"),
}
# Every Odoo version is "odoo"; which API a server speaks is in its credentials.
SERVICE_TYPES["odoo"] = ("odoo",)


def connection_identity(service_type: str, creds: dict, with_version: bool = False) -> str | None:
    """Which mailbox or Odoo user an account is, e.g. "me@x.com" or "me@x.com on
    shop.odoo.com (database shop)". Built from a few safe fields only, never
    passwords, keys or tokens. with_version adds the Odoo version, for the log."""
    if service_type in SERVICE_TYPES["email"]:
        return creds.get("email") or None
    if service_type == "odoo":
        login, url, database = creds.get("login"), creds.get("url"), creds.get("database")
        if not (login and url and database):
            return None
        version = f", Odoo {creds['version']}" if with_version and creds.get("version") else ""
        return f"{login} on {urlsplit(url).hostname or url} (database {database}{version})"
    return None


# IMAP servers that open a Google or Microsoft mailbox; shown by provider name
# instead of the host, which says little to the user or the agent.
GOOGLE_IMAP_HOSTS = {"imap.gmail.com", "imap.googlemail.com"}
MICROSOFT_IMAP_HOSTS = {"outlook.office365.com", "imap-mail.outlook.com"}


def mailbox_server(service_type: str, creds: dict) -> str | None:
    """Where a mailbox lives: "Google", "Microsoft" or the IMAP host. Two
    accounts with the same address (e.g. old cPanel + new Google during a move)
    are told apart by this."""
    if service_type == "gmail":
        return "Google"
    if service_type != "imap":
        return None
    host = creds.get("host", "").strip().rstrip(".").casefold()
    if host in GOOGLE_IMAP_HOSTS:
        return "Google"
    if host in MICROSOFT_IMAP_HOSTS:
        return "Microsoft"
    return host or None


def default_mailbox_name(address: str, server: str | None, address_in_use: bool) -> str:
    """The name of a mailbox the user didn't name: its address, plus where it
    lives when another account already has that address."""
    return f"{address} ({server})" if address_in_use and server else address


def account_target(service_type: str, credentials_encrypted: str) -> str | None:
    """What an account points at, for the activity log (connection_identity)."""
    try:
        creds = json.loads(decrypt_credentials(credentials_encrypted))
    except Exception:
        return None
    return connection_identity(service_type, creds, with_version=True)


@dataclass
class Account:
    id: int
    name: str
    service_type: str
    credentials: dict


# Which account the current MCP tool call resolved to, so a login the provider
# refuses mid-call can flag that account (core.middleware.LoginRefusedMiddleware).
# Holds a dict, not the id itself: sync tools run in a worker thread with a copy
# of the context, and only a shared object carries the id back.
_account_used: ContextVar[dict | None] = ContextVar("zuimcp_account_used", default=None)


@contextmanager
def track_account_used():
    """Yields a dict that gets the `id`, `name`, `service_type` and `target` of
    the account the call used. Nested uses share the outermost dict."""
    holder = _account_used.get()
    if holder is not None:  # an outer middleware is already tracking this call
        yield holder
        return
    holder = {}
    token = _account_used.set(holder)
    try:
        yield holder
    finally:
        _account_used.reset(token)


def _service_types(service: str) -> tuple[str, ...]:
    try:
        return SERVICE_TYPES[service]
    except KeyError:
        raise ValueError(f"Unknown service '{service}'") from None


def _needs_reauth_error(service: str, name: str) -> ValueError:
    return ValueError(
        f"The {service} account '{name}' needs to be reconnected: the provider refused its saved login. "
        f"The user can update the login (or reconnect) in the ZuiMCP dashboard, then retry."
    )


def describe_account(account_id: int, name: str, service_type: str, creds: dict) -> str:
    """One account on one line, the same style everywhere the agent gets a list:

        account:14 · Work inbox · me@x.com (Google)
        account:9 · me@x.com (mail.x.com)
        account:3 · Live · me@x.com on shop.odoo.com (database shop)

    `account` first, as the tool argument is named. The name only when the user
    chose one: a default name (the address, or "address (server)") would just
    repeat what follows."""
    identity = connection_identity(service_type, creds)
    server = mailbox_server(service_type, creds)
    target = f"{identity} ({server})" if identity and server else identity
    defaults = {identity, target, f"{creds.get('database')} ({creds.get('login')})"}
    parts = [f"account:{account_id}"]
    if name.strip() and name.strip() not in defaults:
        parts.append(name.strip())
    if target:
        parts.append(target)
    return " · ".join(parts)


def _describe(row) -> str:
    try:
        creds = json.loads(decrypt_credentials(row.credentials_encrypted))
    except Exception:
        creds = {}
    return describe_account(row.id, row.display_name, row.service_type, creds)


def resolve_account(user_id: str, service: str, account: str | None, capability: str) -> Account:
    db = SessionLocal()
    try:
        rows = db.execute(
            text(
                "SELECT c.id, c.display_name, c.service_type, c.credentials_encrypted, c.status, "
                "COALESCE(p.allowed, false) AS allowed "
                "FROM connections c "
                "LEFT JOIN permissions p ON p.connection_id = c.id AND p.capability = :capability "
                "WHERE c.user_id = :user_id AND c.status IN ('active', 'needs_reauth', 'disabled') "
                "AND c.service_type = ANY(:service_types) "
                "ORDER BY c.id"
            ),
            {
                "user_id": user_id,
                "capability": capability,
                "service_types": list(_service_types(service)),
            },
        ).fetchall()
    finally:
        db.close()

    paused = [r for r in rows if r.status == "disabled"]
    all_rows, rows = rows, [r for r in rows if r.status != "disabled"]

    if not account and not rows:
        if paused:
            raise ValueError(
                f"All of this user's {service} accounts are paused. The user can resume one "
                f"in the ZuiMCP dashboard, then retry."
            )
        raise ValueError(
            f"No active {service} accounts are connected for this user. They can connect "
            f"one in the ZuiMCP dashboard and then retry; no need to reconnect this client."
        )

    if account:
        wanted = account.strip()
        matches = [r for r in all_rows if str(r.id) == wanted]
        if not matches:
            matches = [r for r in all_rows if r.display_name.casefold() == wanted.casefold()]
        if len(matches) > 1:
            # A paused account doesn't make an active one's name ambiguous.
            matches = [r for r in matches if r.status != "disabled"] or matches
        if not matches:
            raise ValueError(
                f"No active {service} account matches '{account}'. "
                f"Call list_accounts to see the valid values."
            )
        if len(matches) > 1:
            ids = ", ".join(str(r.id) for r in matches)
            raise ValueError(
                f"Several {service} accounts are named '{account}'. "
                f"Pass the account id instead: {ids}"
            )
        row = matches[0]
    elif len(rows) == 1:
        row = rows[0]
    else:
        permitted = [r for r in rows if r.allowed]
        if not permitted:
            raise ValueError(
                f"None of this user's {service} accounts allow '{capability}'. "
                f"The user can grant it in the ZuiMCP dashboard, then retry."
            )
        options = "\n".join(
            f"  - {_describe(r)}"
            + (" — needs reconnecting, can't be used now" if r.status == "needs_reauth" else "")
            for r in permitted
        )
        raise ValueError(
            f"This user has several {service} accounts, so `account` is required — it is "
            f"never guessed. Ask the user which one to use if it isn't clear, then retry "
            f"with one of these (accounts that allow '{capability}'):\n{options}"
        )

    # Recorded before the checks below, so a refused call is logged with its account.
    used = _account_used.get()
    if used is not None:
        used.update(
            id=row.id,
            name=row.display_name,
            service_type=row.service_type,
            target=account_target(row.service_type, row.credentials_encrypted),
        )

    if row.status == "disabled":
        raise ValueError(
            f"The {service} account '{row.display_name}' is paused by the user. They can "
            f"resume it in the ZuiMCP dashboard, then retry."
        )

    if row.status == "needs_reauth":
        raise _needs_reauth_error(service, row.display_name)

    if not row.allowed:
        raise ValueError(
            f"The account '{row.display_name}' does not allow '{capability}'. "
            f"The user can grant it in the ZuiMCP dashboard, then retry."
        )

    return Account(
        id=row.id,
        name=row.display_name,
        service_type=row.service_type,
        credentials=json.loads(decrypt_credentials(row.credentials_encrypted)),
    )


def list_user_accounts(user_id: str) -> list[dict]:
    """Every active account the user connected, with the capabilities granted on it."""
    db = SessionLocal()
    try:
        rows = db.execute(
            text(
                "SELECT c.id, c.display_name, c.service_type, c.credentials_encrypted, "
                "COALESCE(array_agg(p.capability ORDER BY p.capability) "
                "FILTER (WHERE p.allowed), '{}') AS allowed "
                "FROM connections c LEFT JOIN permissions p ON p.connection_id = c.id "
                "WHERE c.user_id = :user_id AND c.status = 'active' "
                "GROUP BY c.id ORDER BY c.id"
            ),
            {"user_id": user_id},
        ).fetchall()
    finally:
        db.close()

    service_of = {st: svc for svc, types in SERVICE_TYPES.items() for st in types}
    accounts = []
    for r in rows:
        service = service_of.get(r.service_type)
        if service is None:
            continue  # a connector this server has no tools for yet
        item = {
            "account": str(r.id),
            "name": r.display_name,
            "service": service,
            "provider": r.service_type,
            "allowed": list(r.allowed),
        }
        if service == "odoo":
            # Where it points, never the API key.
            creds = json.loads(decrypt_credentials(r.credentials_encrypted))
            item.update(
                url=creds.get("url"),
                database=creds.get("database"),
                login=creds.get("login"),
                version=creds.get("version"),
            )
        if service == "email":
            creds = json.loads(decrypt_credentials(r.credentials_encrypted))
            item["address"] = creds.get("email")
            # Google / Microsoft / the IMAP host: tells apart two accounts with
            # the same address on different servers.
            item["server"] = mailbox_server(r.service_type, creds)
        accounts.append(item)
    return accounts


def granted_capabilities(user_id: str) -> set[str]:
    """Capabilities granted on at least one of the user's active accounts."""
    db = SessionLocal()
    try:
        rows = db.execute(
            text(
                "SELECT DISTINCT p.capability FROM permissions p "
                "JOIN connections c ON c.id = p.connection_id "
                "WHERE c.user_id = :user_id AND c.status = 'active' AND p.allowed"
            ),
            {"user_id": user_id},
        ).fetchall()
    finally:
        db.close()
    return {r.capability for r in rows}
