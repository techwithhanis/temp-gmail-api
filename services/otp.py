"""Extract one-time passwords (OTP) and magic links from email content."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Codes are usually 4-8 digits, or 6-8 alphanumeric chars shown in isolation.
_DIGIT_CODE = re.compile(r"\b(\d{4,8})\b")
_ALNUM_CODE = re.compile(r"\b(?=[A-Z0-9-]{6,10}\b)(?=.*\d)([A-Z0-9][A-Z0-9-]{4,8}[A-Z0-9])\b")

# Words that typically sit next to a real verification code.
_CONTEXT_WORDS = (
    "otp",
    "one-time",
    "one time",
    "verification code",
    "verify code",
    "security code",
    "login code",
    "sign-in code",
    "sign in code",
    "access code",
    "confirmation code",
    "passcode",
    "pin",
    "code is",
    "your code",
    "use code",
    "enter",
    "auth code",
    "2fa",
)

# Things that look like codes but never are: 4-digit years and all-zero strings.
_NOISE = re.compile(r"(?:19|20)\d{2}|0+")

_MAGIC_LINK = re.compile(
    r"https?://[^\s<>\"']*"
    r"(?:verify|confirm|activate|magic|signin|sign-in|login|token|auth)"
    r"[^\s<>\"']*",
    re.IGNORECASE,
)

_TAG_STRIP = re.compile(r"<[^>]+>")


def _plain_text(message: Dict[str, Any]) -> str:
    """Best-effort plain text for a serialized message."""
    text = (message.get("text") or "").strip()
    if text:
        return text
    html = message.get("html") or ""
    return _TAG_STRIP.sub(" ", html)


def _score(candidate: str, line: str, body: str) -> int:
    """Rank a candidate code: higher is more likely to be the real OTP."""
    score = 0
    lowered = line.lower()
    if any(word in lowered for word in _CONTEXT_WORDS):
        score += 10
    if any(word in body.lower()[:400] for word in _CONTEXT_WORDS):
        score += 2
    if len(candidate) == 6:
        score += 4
    elif len(candidate) in (4, 5, 7, 8):
        score += 2
    if candidate.isdigit():
        score += 1
    return score


def extract_codes(message: Dict[str, Any], limit: int = 5) -> List[str]:
    """Return likely OTP codes from a message, best match first."""
    body = _plain_text(message)
    subject = message.get("subject") or ""
    haystack = f"{subject}\n{body}"

    scored: Dict[str, int] = {}
    for line in haystack.splitlines():
        for pattern in (_DIGIT_CODE, _ALNUM_CODE):
            for match in pattern.finditer(line):
                candidate = match.group(1)
                if _NOISE.fullmatch(candidate):
                    continue
                value = _score(candidate, line, haystack)
                if value <= 2:
                    continue
                scored[candidate] = max(scored.get(candidate, 0), value)

    ranked = sorted(scored.items(), key=lambda item: item[1], reverse=True)
    return [code for code, _ in ranked[:limit]]


def extract_magic_links(message: Dict[str, Any], limit: int = 5) -> List[str]:
    """Return likely verification / magic sign-in links from a message."""
    haystack = f"{_plain_text(message)}\n{message.get('html') or ''}"
    seen: List[str] = []
    for match in _MAGIC_LINK.finditer(haystack):
        link = match.group(0).rstrip(').,"\'')
        if link not in seen:
            seen.append(link)
        if len(seen) >= limit:
            break
    return seen


def extract(message: Dict[str, Any]) -> Dict[str, Any]:
    """Full OTP extraction result for a single message."""
    codes = extract_codes(message)
    links = extract_magic_links(message)
    return {
        "uid": message.get("uid"),
        "subject": message.get("subject"),
        "from": message.get("from"),
        "to": message.get("to"),
        "date": message.get("date"),
        "code": codes[0] if codes else None,
        "codes": codes,
        "magic_link": links[0] if links else None,
        "magic_links": links,
    }


def first_with_code(messages: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return the first message that yields a code or magic link."""
    for message in messages:
        result = extract(message)
        if result["code"] or result["magic_link"]:
            return result
    return None
