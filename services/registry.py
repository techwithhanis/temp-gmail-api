"""SQLite-backed registry that remembers which alias was given to which service."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS aliases (
    alias       TEXT PRIMARY KEY,
    service     TEXT NOT NULL,
    domain      TEXT,
    note        TEXT,
    created_at  TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _domain_of(value: str) -> str:
    """Extract a bare domain from an email address, URL or plain domain."""
    value = (value or "").strip().lower()
    if "<" in value and ">" in value:
        value = value.split("<", 1)[1].split(">", 1)[0]
    if "@" in value:
        value = value.rsplit("@", 1)[1]
    value = value.replace("https://", "").replace("http://", "").split("/", 1)[0]
    if value.startswith("www."):
        value = value[4:]
    return value


def _root_domain(domain: str) -> str:
    """Reduce a hostname to its registrable-ish root (mail.notify.netflix.com -> netflix.com)."""
    parts = _domain_of(domain).split(".")
    if len(parts) <= 2:
        return ".".join(parts)
    # Handle common two-part public suffixes (co.uk, com.au, co.in ...).
    if parts[-2] in {"co", "com", "net", "org", "gov", "ac"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


class AliasRegistry:
    """Stores alias -> service mappings and flags suspicious senders."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or os.getenv("REGISTRY_DB", "aliases.db")
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def register(self, alias: str, service: str, note: str = "") -> Dict[str, Any]:
        """Record that `alias` was handed to `service` (name or domain)."""
        alias = (alias or "").strip().lower()
        service = (service or "").strip()
        if not alias or "@" not in alias:
            raise ValueError("A valid alias email address is required.")
        if not service:
            raise ValueError("A service name or domain is required.")

        domain = _root_domain(service) if "." in service else ""
        row = {
            "alias": alias,
            "service": service,
            "domain": domain,
            "note": note.strip(),
            "created_at": _now(),
        }
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO aliases (alias, service, domain, note, created_at) "
                "VALUES (:alias, :service, :domain, :note, :created_at) "
                "ON CONFLICT(alias) DO UPDATE SET "
                "service=excluded.service, domain=excluded.domain, note=excluded.note",
                row,
            )
        return row

    def list_all(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM aliases ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get(self, alias: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM aliases WHERE alias = ?", ((alias or "").strip().lower(),)
            ).fetchone()
        return dict(row) if row else None

    def delete(self, alias: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM aliases WHERE alias = ?", ((alias or "").strip().lower(),)
            )
        return cursor.rowcount > 0

    def stats(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Per-alias health: volume, unique senders, leak count, and a verdict.

        Tells you which alias has turned into a spam magnet and should be retired.
        """
        rows = self.list_all()
        if not rows:
            return []

        leaks = self.find_leaks(messages)
        leaks_by_alias: Dict[str, int] = {}
        for leak in leaks:
            leaks_by_alias[leak["alias"]] = leaks_by_alias.get(leak["alias"], 0) + 1

        report: List[Dict[str, Any]] = []
        for row in rows:
            alias = row["alias"]
            received = [
                m
                for m in messages
                if alias in {str(a).strip().lower() for a in (m.get("to") or [])}
            ]
            senders = {_root_domain(m.get("from") or "") for m in received}
            senders.discard("")
            leak_count = leaks_by_alias.get(alias, 0)
            last_seen = max((m.get("date") or "" for m in received), default=None) or None

            if leak_count >= 3:
                verdict = "retire"
            elif leak_count:
                verdict = "watch"
            else:
                verdict = "healthy"

            report.append(
                {
                    "alias": alias,
                    "service": row["service"],
                    "messages": len(received),
                    "unique_senders": len(senders),
                    "leaks": leak_count,
                    "last_message": last_seen,
                    "created_at": row["created_at"],
                    "verdict": verdict,
                }
            )
        report.sort(key=lambda item: (item["leaks"], item["messages"]), reverse=True)
        return report

    def find_leaks(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Flag mail that arrived at a registered alias from an unrelated sender.

        If you only ever gave `you+netflix@gmail.com` to Netflix and a casino mails it,
        that service leaked, sold or lost your address.
        """
        known = {row["alias"]: row for row in self.list_all()}
        if not known:
            return []

        leaks: List[Dict[str, Any]] = []
        for message in messages:
            recipients = [str(addr).strip().lower() for addr in (message.get("to") or [])]
            for recipient in recipients:
                entry = known.get(recipient)
                if not entry:
                    continue
                expected = entry.get("domain") or ""
                sender_domain = _root_domain(message.get("from") or "")
                if not sender_domain:
                    continue
                service_token = (entry.get("service") or "").lower().replace(" ", "")
                matches = bool(expected) and sender_domain == expected
                # Fall back to a name match when only a service name was registered.
                if not matches and service_token and service_token in sender_domain:
                    matches = True
                if matches:
                    continue
                leaks.append(
                    {
                        "alias": recipient,
                        "registered_to": entry.get("service"),
                        "expected_domain": expected or None,
                        "sender": message.get("from"),
                        "sender_domain": sender_domain,
                        "subject": message.get("subject"),
                        "date": message.get("date"),
                        "uid": message.get("uid"),
                    }
                )
        return leaks
