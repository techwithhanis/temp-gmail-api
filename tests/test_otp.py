"""Tests for OTP and magic-link extraction."""

from __future__ import annotations

from services import otp


def _msg(text: str, subject: str = "", html: str = "") -> dict:
    return {
        "uid": "1",
        "subject": subject,
        "from": "no-reply@example.com",
        "to": ["john+example@gmail.com"],
        "date": "2026-01-01T10:00:00+00:00",
        "text": text,
        "html": html,
    }


def test_extracts_six_digit_code_with_context():
    message = _msg("Your verification code is 492018. It expires in 10 minutes.")
    assert otp.extract(message)["code"] == "492018"


def test_prefers_code_over_year_and_amounts():
    message = _msg("Copyright 2024. Your login code: 731902. Total 1,299 spent.")
    assert otp.extract(message)["code"] == "731902"


def test_extracts_code_from_subject():
    message = _msg("Hello there.", subject="884213 is your OTP")
    assert "884213" in otp.extract(message)["codes"]


def test_extracts_alphanumeric_code():
    message = _msg("Your security code is A1B2C3 — enter it to continue.")
    assert "A1B2C3" in otp.extract(message)["codes"]


def test_extracts_magic_link():
    message = _msg("Tap to continue: https://app.example.com/verify?token=abc123")
    result = otp.extract(message)
    assert result["magic_link"] == "https://app.example.com/verify?token=abc123"


def test_falls_back_to_html_when_text_empty():
    message = _msg("", html="<p>Your OTP is <b>556677</b></p>")
    assert otp.extract(message)["code"] == "556677"


def test_returns_none_when_nothing_found():
    message = _msg("Thanks for subscribing to our newsletter.")
    result = otp.extract(message)
    assert result["code"] is None and result["magic_link"] is None


def test_first_with_code_skips_irrelevant_mail():
    messages = [
        _msg("Weekly digest, nothing to see."),
        _msg("Your access code is 220044"),
    ]
    found = otp.first_with_code(messages)
    assert found is not None and found["code"] == "220044"
