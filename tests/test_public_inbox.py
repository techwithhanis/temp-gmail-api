"""Tests for public (guest) temp-mail mode."""

from __future__ import annotations

import pytest

from services.public_inbox import PublicInboxError, PublicInboxStore, canonical, matches_alias


@pytest.fixture()
def store(tmp_path):
    return PublicInboxStore(str(tmp_path / "guests.db"), base_email="john.doe@gmail.com")


def test_create_returns_gmail_alias_and_token(store):
    inbox = store.create()
    assert inbox["alias"].endswith("@gmail.com")
    assert inbox["alias"].startswith("john.doe+")
    assert len(inbox["token"]) > 16


def test_dot_style_has_no_plus_sign(store):
    inbox = store.create(style="dot")
    local = inbox["alias"].split("@")[0]
    assert "+" not in local
    assert local.replace(".", "") == "johndoe"


def test_aliases_are_unique(store):
    aliases = {store.create()["alias"] for _ in range(10)}
    assert len(aliases) == 10


def test_resolve_returns_entry(store):
    inbox = store.create()
    assert store.resolve(inbox["token"])["alias"] == inbox["alias"]


def test_resolve_rejects_unknown_token(store):
    with pytest.raises(PublicInboxError):
        store.resolve("nope")


def test_expired_inbox_is_rejected_and_purged(store):
    inbox = store.create(ttl_minutes=5)
    with store._connect() as conn:
        conn.execute(
            "UPDATE guest_inboxes SET expires_at = ? WHERE token = ?",
            ("2000-01-01T00:00:00+00:00", inbox["token"]),
        )
    with pytest.raises(PublicInboxError):
        store.resolve(inbox["token"])
    assert store.active() == []


def test_extend_pushes_expiry_out(store):
    inbox = store.create(ttl_minutes=5)
    extended = store.extend(inbox["token"], minutes=120)
    assert extended["expires_at"] > inbox["expires_at"]


def test_release(store):
    inbox = store.create()
    assert store.release(inbox["token"]) is True
    assert store.release(inbox["token"]) is False


def test_requires_configured_base_email(tmp_path):
    store = PublicInboxStore(str(tmp_path / "x.db"), base_email="")
    with pytest.raises(PublicInboxError):
        store.create()


def test_pool_spreads_guests_across_accounts(tmp_path):
    store = PublicInboxStore(
        str(tmp_path / "pool.db"),
        base_email="one@gmail.com",
        accounts=["two@gmail.com", "three@gmail.com"],
    )
    used = {store.create()["account"] for _ in range(6)}
    assert used == {"one@gmail.com", "two@gmail.com", "three@gmail.com"}


def test_pool_alias_belongs_to_its_account(tmp_path):
    store = PublicInboxStore(
        str(tmp_path / "pool2.db"), base_email="", accounts=["only@gmail.com"]
    )
    inbox = store.create()
    assert inbox["account"] == "only@gmail.com"
    assert inbox["alias"].startswith("only+")


def test_canonical_ignores_dots_and_keeps_tag():
    assert canonical("J.o.h.n@gmail.com") == "john@gmail.com"
    assert canonical("john+netflix@googlemail.com") == "john+netflix@gmail.com"
    assert canonical("Someone <J.OHN@gmail.com>") == "john@gmail.com"


def test_canonical_leaves_other_domains_alone():
    assert canonical("First.Last@example.com") == "first.last@example.com"


def test_matches_alias_handles_dot_variations():
    message = {"to": ["jo.hn.doe@gmail.com"]}
    assert matches_alias(message, "john.doe@gmail.com") is True
    assert matches_alias(message, "other@gmail.com") is False


def test_matches_alias_checks_cc():
    message = {"to": ["someone@else.com"], "cc": ["john+tag@gmail.com"]}
    assert matches_alias(message, "john+tag@gmail.com") is True
