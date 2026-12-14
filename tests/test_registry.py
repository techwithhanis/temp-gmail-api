"""Tests for the alias registry and leak detection."""

from __future__ import annotations

import pytest

from services.registry import AliasRegistry


@pytest.fixture()
def registry(tmp_path):
    return AliasRegistry(str(tmp_path / "test-aliases.db"))


def _mail(to: str, sender: str, subject: str = "Hello") -> dict:
    return {
        "uid": "9",
        "subject": subject,
        "from": sender,
        "to": [to],
        "date": "2026-01-01T10:00:00+00:00",
    }


def test_register_and_list(registry):
    registry.register("john+netflix@gmail.com", "netflix.com", note="streaming")
    rows = registry.list_all()
    assert len(rows) == 1
    assert rows[0]["alias"] == "john+netflix@gmail.com"
    assert rows[0]["domain"] == "netflix.com"


def test_register_requires_valid_alias(registry):
    with pytest.raises(ValueError):
        registry.register("not-an-email", "netflix.com")


def test_register_requires_service(registry):
    with pytest.raises(ValueError):
        registry.register("john+x@gmail.com", "")


def test_register_is_idempotent(registry):
    registry.register("john+x@gmail.com", "shop.com")
    registry.register("john+x@gmail.com", "shop.com", note="updated")
    rows = registry.list_all()
    assert len(rows) == 1 and rows[0]["note"] == "updated"


def test_delete(registry):
    registry.register("john+x@gmail.com", "shop.com")
    assert registry.delete("john+x@gmail.com") is True
    assert registry.delete("john+x@gmail.com") is False


def test_expected_sender_is_not_a_leak(registry):
    registry.register("john+netflix@gmail.com", "netflix.com")
    leaks = registry.find_leaks(
        [_mail("john+netflix@gmail.com", "info@mail.netflix.com")]
    )
    assert leaks == []


def test_unrelated_sender_is_flagged(registry):
    registry.register("john+netflix@gmail.com", "netflix.com")
    leaks = registry.find_leaks(
        [_mail("john+netflix@gmail.com", "promo@spamcasino.biz", "You won!")]
    )
    assert len(leaks) == 1
    assert leaks[0]["sender_domain"] == "spamcasino.biz"
    assert leaks[0]["registered_to"] == "netflix.com"


def test_service_name_match_is_not_a_leak(registry):
    registry.register("john+spotify@gmail.com", "Spotify")
    leaks = registry.find_leaks(
        [_mail("john+spotify@gmail.com", "no-reply@spotify.com")]
    )
    assert leaks == []


def test_unregistered_alias_is_ignored(registry):
    registry.register("john+netflix@gmail.com", "netflix.com")
    leaks = registry.find_leaks([_mail("john+other@gmail.com", "anyone@random.io")])
    assert leaks == []
