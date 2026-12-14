"""Tests for webhook subscriptions, signing and the inbox watcher."""

from __future__ import annotations

import pytest

from services import webhooks
from services.webhooks import InboxWatcher, WebhookStore, sign


@pytest.fixture()
def store(tmp_path):
    return WebhookStore(str(tmp_path / "hooks.db"))


def _mail(uid: str, to: str) -> dict:
    return {
        "uid": uid,
        "subject": "Your code is 445566",
        "from": "no-reply@service.com",
        "to": [to],
        "date": "2026-01-01T10:00:00+00:00",
        "text": "Your verification code is 445566",
    }


class FakeImap:
    def __init__(self, messages):
        self.messages = messages

    def list_messages(self, limit=20, **kwargs):
        return self.messages[:limit]


def test_add_requires_http_url(store):
    with pytest.raises(ValueError):
        store.add("ftp://example.com/hook")


def test_add_generates_secret_and_id(store):
    hook = store.add("https://example.com/hook")
    assert hook["id"] and len(hook["secret"]) >= 16
    assert len(store.list_all()) == 1


def test_delete(store):
    hook = store.add("https://example.com/hook")
    assert store.delete(hook["id"]) is True
    assert store.delete(hook["id"]) is False


def test_matching_filters_by_alias(store):
    store.add("https://example.com/all")
    store.add("https://example.com/netflix", alias="john+netflix@gmail.com")

    matched = store.matching(["john+netflix@gmail.com"])
    assert len(matched) == 2

    matched = store.matching(["john+other@gmail.com"])
    assert len(matched) == 1  # only the catch-all hook


def test_signature_is_stable_and_secret_dependent():
    body = b'{"event":"message"}'
    assert sign("secret", body) == sign("secret", body)
    assert sign("secret", body) != sign("other", body)
    assert sign("secret", body).startswith("sha256=")


def test_watcher_fires_only_for_new_mail(store, monkeypatch):
    sent = []
    monkeypatch.setattr(
        webhooks, "deliver", lambda hook, payload, timeout=10: sent.append(payload) or "200"
    )

    store.add("https://example.com/hook", alias="john+netflix@gmail.com")
    imap = FakeImap([_mail("1", "john+netflix@gmail.com")])
    watcher = InboxWatcher(imap, store)

    # Prime with existing mail: nothing should fire.
    watcher._seen.add("1")
    watcher._check_once()
    assert sent == []

    # New mail arrives.
    imap.messages.insert(0, _mail("2", "john+netflix@gmail.com"))
    watcher._check_once()
    assert len(sent) == 1
    assert sent[0]["message"]["uid"] == "2"


def test_watcher_enriches_payload_with_otp(store, monkeypatch):
    sent = []
    monkeypatch.setattr(
        webhooks, "deliver", lambda hook, payload, timeout=10: sent.append(payload) or "200"
    )
    store.add("https://example.com/hook")

    from services import otp

    watcher = InboxWatcher(
        FakeImap([_mail("7", "john+x@gmail.com")]),
        store,
        enrich=lambda message: {"otp": otp.extract(message)},
    )
    watcher._check_once()
    assert sent[0]["otp"]["code"] == "445566"


def test_watcher_status_reports_not_running(store):
    watcher = InboxWatcher(FakeImap([]), store)
    status = watcher.status()
    assert status["running"] is False and status["subscriptions"] == 0
