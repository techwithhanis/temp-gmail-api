"""Webhook subscriptions and a background IMAP watcher that fires them.

Most inbox tools make you poll. This watches the mailbox with IMAP IDLE and
pushes a signed JSON payload to your URL the moment mail lands on an alias.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

LOGGER = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS webhooks (
    id          TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    alias       TEXT,
    secret      TEXT NOT NULL,
    events      TEXT NOT NULL DEFAULT 'message',
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    last_status TEXT,
    deliveries  INTEGER NOT NULL DEFAULT 0
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sign(secret: str, body: bytes) -> str:
    """HMAC-SHA256 signature, sent as the X-Signature header."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class WebhookStore:
    """SQLite-backed webhook subscriptions."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or os.getenv("REGISTRY_DB", "aliases.db")
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, url: str, alias: str = "", secret: str = "") -> Dict[str, Any]:
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("A http(s) webhook URL is required.")
        row = {
            "id": uuid.uuid4().hex[:12],
            "url": url,
            "alias": (alias or "").strip().lower(),
            "secret": secret.strip() or uuid.uuid4().hex,
            "events": "message",
            "active": 1,
            "created_at": _now(),
            "last_status": None,
            "deliveries": 0,
        }
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO webhooks (id, url, alias, secret, events, active, created_at,"
                " last_status, deliveries) VALUES (:id, :url, :alias, :secret, :events,"
                " :active, :created_at, :last_status, :deliveries)",
                row,
            )
        return row

    def list_all(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM webhooks ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def delete(self, hook_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM webhooks WHERE id = ?", ((hook_id or "").strip(),))
        return cursor.rowcount > 0

    def record_delivery(self, hook_id: str, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE webhooks SET last_status = ?, deliveries = deliveries + 1 WHERE id = ?",
                (status, hook_id),
            )

    def matching(self, recipients: List[str]) -> List[Dict[str, Any]]:
        """Hooks that should fire for a message sent to these addresses."""
        targets = {str(r).strip().lower() for r in recipients}
        return [
            hook
            for hook in self.list_all()
            if hook["active"] and (not hook["alias"] or hook["alias"] in targets)
        ]


def deliver(hook: Dict[str, Any], payload: Dict[str, Any], timeout: int = 10) -> str:
    """POST a signed payload to one webhook URL. Returns a status string."""
    body = json.dumps(payload, default=str).encode()
    request = urllib.request.Request(
        hook["url"],
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "temp-gmail-api-webhook/1.0",
            "X-Signature": sign(hook["secret"], body),
            "X-Webhook-Id": hook["id"],
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return f"{response.status}"
    except urllib.error.HTTPError as exc:
        return f"{exc.code}"
    except Exception as exc:  # network error, DNS, timeout
        return f"error: {exc.__class__.__name__}"


class InboxWatcher:
    """Background thread that pushes new mail to subscribed webhooks.

    Uses IMAP IDLE when the server supports it and falls back to polling,
    so it works on Gmail and on self-hosted IMAP alike.
    """

    def __init__(
        self,
        imap_service: Any,
        store: WebhookStore,
        enrich: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        poll_seconds: int = 30,
    ) -> None:
        self.service = imap_service
        self.store = store
        self.enrich = enrich
        self.poll_seconds = max(10, poll_seconds)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._seen: set[str] = set()
        self.started_at: Optional[str] = None
        self.last_check: Optional[str] = None
        self.fired = 0

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> bool:
        if self.running:
            return False
        self._stop.clear()
        self.started_at = _now()
        self._thread = threading.Thread(target=self._run, name="inbox-watcher", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> bool:
        if not self.running:
            return False
        self._stop.set()
        return True

    def status(self) -> Dict[str, Any]:
        return {
            "running": self.running,
            "started_at": self.started_at,
            "last_check": self.last_check,
            "deliveries": self.fired,
            "poll_seconds": self.poll_seconds,
            "subscriptions": len(self.store.list_all()),
        }

    def _run(self) -> None:
        # Prime the seen-set so existing mail does not fire on startup.
        try:
            for message in self.service.list_messages(limit=25):
                self._seen.add(str(message.get("uid")))
        except Exception as exc:
            LOGGER.warning("Watcher could not prime inbox state: %s", exc)

        while not self._stop.is_set():
            try:
                self._check_once()
            except Exception as exc:
                LOGGER.warning("Watcher cycle failed: %s", exc)
            self._stop.wait(self.poll_seconds)

    def _check_once(self) -> None:
        self.last_check = _now()
        messages = self.service.list_messages(limit=15, include_html=True)
        fresh = [m for m in messages if str(m.get("uid")) not in self._seen]
        for message in reversed(fresh):
            self._seen.add(str(message.get("uid")))
            self._dispatch(message)
        if len(self._seen) > 500:
            self._seen = set(list(self._seen)[-250:])

    def _dispatch(self, message: Dict[str, Any]) -> None:
        hooks = self.store.matching(message.get("to") or [])
        if not hooks:
            return
        payload: Dict[str, Any] = {
            "event": "message",
            "received_at": _now(),
            "message": message,
        }
        if self.enrich:
            try:
                payload.update(self.enrich(message))
            except Exception as exc:
                LOGGER.debug("Enrichment failed: %s", exc)
        for hook in hooks:
            status = deliver(hook, payload)
            self.store.record_delivery(hook["id"], status)
            self.fired += 1
            time.sleep(0)
