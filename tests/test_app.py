"""Unit and API tests for TechWithHanish Temp-Gmail API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pytest

from main import create_app
from services.alias_generator import (
    AliasValidationError,
    generate_dot_aliases,
    generate_plus_alias,
    normalize_gmail_address,
)
from services.imap_client import ImapConfigError, ImapSettings


class FakeImapService:
    """In-memory stub of GmailImapService for unit tests."""

    def __init__(self, configured: bool = True) -> None:
        self.settings = ImapSettings(
            host="imap.gmail.com",
            email="hanish@gmail.com" if configured else "",
            app_password="app-password" if configured else "",
        )
        self.configured = configured
        self.messages: List[Dict[str, Any]] = [
            {
                "uid": "101",
                "subject": "Verification Code",
                "from": "noreply@example.com",
                "to": ["h.anish@gmail.com"],
                "date": "2026-12-14T12:00:00",
                "text": "Your OTP is 482910.",
                "html": "<p>Your OTP is 482910.</p>",
                "seen": False,
            }
        ]

    def list_messages(
        self,
        limit: int = 20,
        to_filter: Optional[str] = None,
        from_filter: Optional[str] = None,
        unread_only: bool = False,
        include_html: bool = False,
    ) -> List[Dict[str, Any]]:
        if not self.configured:
            raise ImapConfigError("IMAP not configured")
        items = self.messages
        if to_filter:
            items = [m for m in items if to_filter in m["to"]]
        if from_filter:
            items = [m for m in items if from_filter in m["from"]]
        if unread_only:
            items = [m for m in items if not m["seen"]]
        result = []
        for m in items[:limit]:
            copy = dict(m)
            if not include_html:
                copy.pop("html", None)
            result.append(copy)
        return result

    def get_message(self, uid: str, include_html: bool = True) -> Optional[Dict[str, Any]]:
        if not self.configured:
            raise ImapConfigError("IMAP not configured")
        for m in self.messages:
            if m["uid"] == uid:
                copy = dict(m)
                if not include_html:
                    copy.pop("html", None)
                return copy
        return None

    def delete_message(self, uid: str) -> bool:
        if not self.configured:
            raise ImapConfigError("IMAP not configured")
        before = len(self.messages)
        self.messages = [m for m in self.messages if m["uid"] != uid]
        return len(self.messages) < before


def test_normalize_and_dot_aliases() -> None:
    local, domain = normalize_gmail_address("H.a.n.i.s.h+shop@gmail.com")
    assert local == "hanish"
    assert domain == "gmail.com"

    aliases = generate_dot_aliases("hanish@gmail.com", count=10)
    assert len(aliases) == 10
    assert len(set(aliases)) == 10
    assert all(a.endswith("@gmail.com") for a in aliases)
    assert all(a.split("@")[0].replace(".", "") == "hanish" for a in aliases)


def test_plus_alias_and_validation() -> None:
    alias = generate_plus_alias("hanish@gmail.com", tag="dev_01")
    assert alias == "hanish+dev_01@gmail.com"

    with pytest.raises(AliasValidationError):
        normalize_gmail_address("user@yahoo.com")

    with pytest.raises(AliasValidationError):
        generate_dot_aliases("hanish@gmail.com", count=0)


def test_api_routes() -> None:
    app = create_app(imap_service=FakeImapService(configured=True))  # type: ignore[arg-type]
    client = app.test_client()

    res = client.get("/")
    assert res.status_code == 200
    assert b"TechWithHanish" in res.data

    health = client.get("/api/health").get_json()
    assert health["status"] == "ok"
    assert health["author"] == "techwithhanish"
    assert health["imap_configured"] is True

    aliases = client.get("/api/aliases?email=hanish@gmail.com&count=5").get_json()
    assert aliases["count"] == 5
    assert len(aliases["aliases"]) == 5

    msgs = client.get("/api/messages?to=h.anish@gmail.com").get_json()
    assert msgs["count"] == 1
    assert msgs["messages"][0]["uid"] == "101"

    single = client.get("/api/messages/101").get_json()
    assert single["subject"] == "Verification Code"

    deleted = client.delete("/api/messages/101").get_json()
    assert deleted["status"] == "deleted"

    missing = client.get("/api/messages/101")
    assert missing.status_code == 404


def test_unconfigured_imap_returns_503() -> None:
    app = create_app(imap_service=FakeImapService(configured=False))  # type: ignore[arg-type]
    client = app.test_client()

    res = client.get("/api/messages")
    assert res.status_code == 503
