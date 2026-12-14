"""Public (guest) temp-mail mode.

Hands any visitor a throwaway **real gmail.com address** — a random alias of the
single Gmail account this server is configured with — plus a private token that
scopes them to that address only. No signup, no setup, works like a temp-mail
site, except the addresses are genuine gmail.com ones that sites accept.

What this cannot do: receive mail for a gmail.com address the server does not
own. Only aliases of the configured account are possible.
"""

from __future__ import annotations

import os
import random
import secrets
import sqlite3
import string
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS guest_inboxes (
    token       TEXT PRIMARY KEY,
    alias       TEXT NOT NULL,
    account     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_guest_alias ON guest_inboxes (alias);
"""

_WORDS = (
    "swift blue calm rapid quiet lunar solar amber noble brave "
    "jade onyx vivid crisp north plain spark storm "
).split()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


class PublicInboxError(RuntimeError):
    """Raised when a guest inbox cannot be created or found."""


class PublicInboxStore:
    """Issues and resolves short-lived guest aliases."""

    def __init__(self, db_path: Optional[str] = None, base_email: str = "",
                 ttl_minutes: int = 60, accounts: Optional[List[str]] = None) -> None:
        self.db_path = db_path or os.getenv("REGISTRY_DB", "aliases.db")
        self.base_email = (base_email or "").strip().lower()
        # A pool spreads guests across several Gmail accounts so no single
        # mailbox carries every visitor.
        self.accounts = [a.strip().lower() for a in (accounts or []) if a.strip()]
        if self.base_email and self.base_email not in self.accounts:
            self.accounts.insert(0, self.base_email)
        self.ttl_minutes = max(5, ttl_minutes)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            # Migrate databases created before the account pool existed.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(guest_inboxes)")}
            if "account" not in columns:
                conn.execute(
                    "ALTER TABLE guest_inboxes ADD COLUMN account TEXT NOT NULL DEFAULT ''"
                )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # -- alias shapes -----------------------------------------------------

    def _random_tag(self) -> str:
        word = random.choice(_WORDS)
        suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=5))
        return f"{word}{suffix}"

    def pick_account(self) -> str:
        """Choose the Gmail account a new guest alias is carved out of."""
        pool = [a for a in self.accounts if "@" in a]
        if not pool:
            raise PublicInboxError(
                "Public mode needs GMAIL_EMAIL (or GMAIL_ACCOUNTS) configured on the server."
            )
        # Least-loaded account wins, so guests spread evenly across the pool.
        counts = {account: 0 for account in pool}
        for row in self.active():
            account = row.get("account") or ""
            if account in counts:
                counts[account] += 1
        fewest = min(counts.values())
        return random.choice([a for a, n in counts.items() if n == fewest])

    def _build_alias(self, style: str = "plus", account: str = "") -> str:
        account = (account or self.base_email).strip().lower()
        if not account or "@" not in account:
            raise PublicInboxError(
                "Public mode needs GMAIL_EMAIL to be configured on the server."
            )
        local, domain = account.split("@", 1)
        # Only Gmail ignores dots; Outlook, Yahoo and the rest need +tags.
        if style == "dot" and domain not in {"gmail.com", "googlemail.com"}:
            style = "plus"
        if style == "dot":
            # A dot variation is a plain-looking gmail.com address with no plus sign.
            bare = local.replace(".", "")
            if len(bare) < 2:
                raise PublicInboxError("Base address is too short for dot aliases.")
            positions = sorted(random.sample(range(1, len(bare)), k=min(2, len(bare) - 1)))
            out, last = [], 0
            for position in positions:
                out.append(bare[last:position])
                last = position
            out.append(bare[last:])
            return ".".join(out) + "@" + domain
        return f"{local}+{self._random_tag()}@{domain}"

    # -- guest sessions ---------------------------------------------------

    def create(self, style: str = "plus", ttl_minutes: Optional[int] = None) -> Dict[str, Any]:
        """Issue a new guest inbox and return its address and private token."""
        account = self.pick_account()
        alias = self._build_alias("dot" if style == "dot" else "plus", account=account)
        token = secrets.token_urlsafe(18)
        created = _now()
        ttl = max(5, min(ttl_minutes or self.ttl_minutes, 24 * 60))
        expires = created + timedelta(minutes=ttl)

        row = {
            "token": token,
            "alias": alias,
            "account": account,
            "created_at": _iso(created),
            "expires_at": _iso(expires),
        }
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO guest_inboxes (token, alias, account, created_at, expires_at) "
                "VALUES (:token, :alias, :account, :created_at, :expires_at)",
                row,
            )
        return {**row, "expires_in_minutes": ttl}

    def resolve(self, token: str) -> Dict[str, Any]:
        """Return the guest inbox for a token, or raise if unknown or expired."""
        token = (token or "").strip()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM guest_inboxes WHERE token = ?", (token,)
            ).fetchone()
        if not row:
            raise PublicInboxError("Unknown or expired inbox token.")
        entry = dict(row)
        if datetime.fromisoformat(entry["expires_at"]) < _now():
            self.release(token)
            raise PublicInboxError("This inbox has expired. Create a new one.")
        return entry

    def extend(self, token: str, minutes: int = 60) -> Dict[str, Any]:
        """Push an inbox's expiry further out."""
        entry = self.resolve(token)
        new_expiry = _now() + timedelta(minutes=max(5, min(minutes, 24 * 60)))
        with self._connect() as conn:
            conn.execute(
                "UPDATE guest_inboxes SET expires_at = ? WHERE token = ?",
                (_iso(new_expiry), entry["token"]),
            )
        entry["expires_at"] = _iso(new_expiry)
        return entry

    def release(self, token: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM guest_inboxes WHERE token = ?", ((token or "").strip(),)
            )
        return cursor.rowcount > 0

    def purge_expired(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM guest_inboxes WHERE expires_at < ?", (_iso(_now()),)
            )
        return cursor.rowcount

    def active(self) -> List[Dict[str, Any]]:
        self.purge_expired()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT alias, account, created_at, expires_at FROM guest_inboxes "
                "ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]


def matches_alias(message: Dict[str, Any], alias: str) -> bool:
    """True when a message was addressed to this guest alias.

    Gmail delivers dot variations and +tags to the same inbox, and some senders
    normalise the address, so compare on Gmail's own canonical form.
    """
    target = canonical(alias)
    for field in ("to", "cc", "bcc"):
        for address in message.get(field) or []:
            if canonical(str(address)) == target:
                return True
    # Some senders only put the alias in the delivered-to header text.
    return alias.lower() in (message.get("delivered_to") or "").lower()


def canonical(address: str) -> str:
    """Gmail's canonical form: lowercase, dots removed, +tag kept (it is the identity)."""
    address = (address or "").strip().lower()
    if "<" in address and ">" in address:
        address = address.split("<", 1)[1].split(">", 1)[0]
    if "@" not in address:
        return address
    local, domain = address.rsplit("@", 1)
    if domain in {"gmail.com", "googlemail.com"}:
        tag = ""
        if "+" in local:
            local, tag = local.split("+", 1)
        local = local.replace(".", "")
        return f"{local}+{tag}@gmail.com" if tag else f"{local}@gmail.com"
    return f"{local}@{domain}"
