"""Verification helpers: email, disposable domains, phone numbers and card BINs.

Everything here runs locally — DNS lookups at most. No paid third-party API,
no credits, no per-request cost.
"""

from __future__ import annotations

import hashlib
import re
import socket
from typing import Any, Dict, List, Optional

try:  # optional, improves MX checking
    import dns.resolver  # type: ignore

    _HAS_DNS = True
except Exception:  # pragma: no cover - exercised only without dnspython
    _HAS_DNS = False

try:  # optional, improves phone parsing
    import phonenumbers  # type: ignore

    _HAS_PHONENUMBERS = True
except Exception:  # pragma: no cover
    _HAS_PHONENUMBERS = False


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

_ROLE_LOCALS = {
    "admin", "administrator", "billing", "contact", "help", "info", "hello",
    "mail", "marketing", "noreply", "no-reply", "office", "postmaster", "root",
    "sales", "security", "support", "team", "webmaster", "abuse",
}

# A seed list; the heuristic below catches the long tail.
_DISPOSABLE_DOMAINS = {
    "10minutemail.com", "20minutemail.com", "33mail.com", "burnermail.io",
    "dispostable.com", "guerrillamail.com", "mail-temp.com", "mailinator.com",
    "maildrop.cc", "mailnesia.com", "mohmal.com", "sharklasers.com",
    "temp-mail.org", "tempail.com", "tempmail.com", "tempmailo.com",
    "throwawaymail.com", "trashmail.com", "yopmail.com", "getnada.com",
    "emailondeck.com", "fakeinbox.com", "mytemp.email", "moakt.com",
    "spamgourmet.com", "tmail.ws", "inboxkitten.com", "mailcatch.com",
}

_DISPOSABLE_HINTS = (
    "temp", "tmp", "trash", "throwaway", "disposable", "fake", "burner",
    "minutemail", "spam", "junk", "guerrilla", "yopmail", "mailinator",
)

_FREE_PROVIDERS = {
    "gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com",
    "live.com", "aol.com", "icloud.com", "proton.me", "protonmail.com",
    "gmx.com", "mail.com", "zoho.com", "yandex.com", "rediffmail.com",
}


# --------------------------------------------------------------------------
# email
# --------------------------------------------------------------------------

def _mx_records(domain: str) -> List[str]:
    """Mail servers for a domain, best effort."""
    if _HAS_DNS:
        try:
            answers = dns.resolver.resolve(domain, "MX", lifetime=5)
            return sorted(str(r.exchange).rstrip(".").lower() for r in answers)
        except Exception:
            return []
    # Fallback: a domain that resolves at all can usually receive mail.
    try:
        socket.getaddrinfo(domain, None)
        return []
    except Exception:
        return []


def _domain_resolves(domain: str) -> bool:
    try:
        socket.getaddrinfo(domain, None)
        return True
    except Exception:
        return False


def is_disposable(domain: str) -> Dict[str, Any]:
    """Score a domain 0-100 on how disposable it looks."""
    domain = (domain or "").strip().lower().lstrip("@")
    if not domain:
        return {"domain": domain, "disposable": False, "score": 0, "reasons": ["empty"]}

    reasons: List[str] = []
    score = 0
    if domain in _DISPOSABLE_DOMAINS:
        score = 100
        reasons.append("known disposable provider")
    else:
        for hint in _DISPOSABLE_HINTS:
            if hint in domain:
                score = max(score, 70)
                reasons.append(f"name contains '{hint}'")
                break
        if domain.count("-") >= 2:
            score = max(score, score + 10)
            reasons.append("unusual hyphenation")
        if len(domain.split(".")[0]) <= 3 and domain not in _FREE_PROVIDERS:
            score = max(score, score + 5)
            reasons.append("very short domain")

    if domain in _FREE_PROVIDERS:
        score = 0
        reasons = ["mainstream free provider"]

    score = max(0, min(score, 100))
    return {
        "domain": domain,
        "disposable": score >= 60,
        "score": score,
        "reasons": reasons or ["no disposable signals"],
    }


def verify_email(email: str, check_dns: bool = True) -> Dict[str, Any]:
    """Validate an address: syntax, domain, MX, disposable, role, free provider."""
    email = (email or "").strip()
    result: Dict[str, Any] = {
        "email": email,
        "valid_syntax": bool(_EMAIL_RE.match(email)),
        "domain": "",
        "local": "",
        "deliverable": None,
        "mx": [],
        "disposable": False,
        "disposable_score": 0,
        "role_account": False,
        "free_provider": False,
        "gravatar": None,
        "reason": "",
    }
    if not result["valid_syntax"]:
        result["reason"] = "Address does not look like an email address."
        return result

    local, domain = email.rsplit("@", 1)
    domain = domain.lower()
    result["local"], result["domain"] = local, domain
    result["role_account"] = local.lower() in _ROLE_LOCALS
    result["free_provider"] = domain in _FREE_PROVIDERS

    disposable = is_disposable(domain)
    result["disposable"] = disposable["disposable"]
    result["disposable_score"] = disposable["score"]

    digest = hashlib.md5(email.lower().encode()).hexdigest()
    result["gravatar"] = f"https://www.gravatar.com/avatar/{digest}?d=404"

    if check_dns:
        mx = _mx_records(domain)
        result["mx"] = mx
        if mx:
            result["deliverable"] = True
            result["reason"] = "Domain has mail servers."
        elif _domain_resolves(domain):
            result["deliverable"] = None
            result["reason"] = "Domain resolves but no MX record was found."
        else:
            result["deliverable"] = False
            result["reason"] = "Domain does not resolve."
    else:
        result["reason"] = "Syntax only; DNS checks were skipped."

    return result


# --------------------------------------------------------------------------
# phone
# --------------------------------------------------------------------------

_COUNTRY_RULES = {
    "91": ("IN", 10), "1": ("US", 10), "44": ("GB", 10), "61": ("AU", 9),
    "49": ("DE", 10), "33": ("FR", 9), "81": ("JP", 10), "86": ("CN", 11),
    "971": ("AE", 9), "880": ("BD", 10), "92": ("PK", 10), "234": ("NG", 10),
}


def verify_phone(number: str, region: str = "") -> Dict[str, Any]:
    """Validate and format a phone number."""
    raw = (number or "").strip()
    digits = re.sub(r"\D", "", raw)
    result: Dict[str, Any] = {
        "input": raw,
        "valid": False,
        "e164": None,
        "country_code": None,
        "region": region.upper() or None,
        "national_number": None,
        "type": None,
        "carrier_hint": None,
        "method": "phonenumbers" if _HAS_PHONENUMBERS else "heuristic",
    }
    if not digits:
        return result

    if _HAS_PHONENUMBERS:
        try:
            parsed = phonenumbers.parse(raw if raw.startswith("+") else f"+{digits}",
                                        region.upper() or None)
            result["valid"] = phonenumbers.is_valid_number(parsed)
            result["country_code"] = str(parsed.country_code)
            result["national_number"] = str(parsed.national_number)
            result["e164"] = phonenumbers.format_number(
                parsed, phonenumbers.PhoneNumberFormat.E164
            )
            number_type = phonenumbers.number_type(parsed)
            result["type"] = {
                0: "fixed_line", 1: "mobile", 2: "fixed_line_or_mobile",
                3: "toll_free", 4: "premium_rate",
            }.get(number_type, "unknown")
            result["region"] = phonenumbers.region_code_for_number(parsed) or result["region"]
            return result
        except Exception:
            pass  # fall through to the heuristic

    for code in sorted(_COUNTRY_RULES, key=len, reverse=True):
        if digits.startswith(code) and len(digits) == len(code) + _COUNTRY_RULES[code][1]:
            result.update(
                valid=True,
                country_code=code,
                region=_COUNTRY_RULES[code][0],
                national_number=digits[len(code):],
                e164=f"+{digits}",
            )
            return result

    if region.upper() == "IN" and len(digits) == 10 and digits[0] in "6789":
        result.update(valid=True, country_code="91", region="IN",
                      national_number=digits, e164=f"+91{digits}")
    return result


# --------------------------------------------------------------------------
# card BIN
# --------------------------------------------------------------------------

def _luhn_ok(number: str) -> bool:
    digits = [int(d) for d in number if d.isdigit()]
    if len(digits) < 12:
        return False
    checksum = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def _network_for(number: str) -> str:
    n = number
    two, four = int(n[:2] or 0), int(n[:4] or 0)
    if n.startswith("4"):
        return "Visa"
    if 51 <= two <= 55 or 2221 <= four <= 2720:
        return "Mastercard"
    if two in (34, 37):
        return "American Express"
    if n.startswith("6011") or two == 65 or 644 <= int(n[:3] or 0) <= 649:
        return "Discover"
    if 3528 <= four <= 3589:
        return "JCB"
    if two in (36, 38) or 300 <= int(n[:3] or 0) <= 305:
        return "Diners Club"
    if four in (6069, 6521, 6522):
        return "RuPay"
    if two in (50, 56, 57, 58, 63, 67):
        return "Maestro"
    if n.startswith("62"):
        return "UnionPay"
    return "Unknown"


def lookup_bin(value: str) -> Dict[str, Any]:
    """Identify a card's network and shape from its BIN/IIN, offline.

    Accepts a 6-8 digit BIN or a full card number. A full number is also Luhn
    checked. The issuing bank name needs a licensed BIN database, which this
    does not ship, so `bank` stays null.
    """
    digits = re.sub(r"\D", "", value or "")
    result: Dict[str, Any] = {
        "input": value,
        "bin": digits[:8] or None,
        "network": None,
        "type": None,
        "bank": None,
        "length": len(digits),
        "luhn_valid": None,
        "valid_bin": len(digits) >= 6,
    }
    if len(digits) < 6:
        result["reason"] = "Give at least 6 digits (the BIN/IIN)."
        return result

    network = _network_for(digits)
    result["network"] = network
    result["type"] = {
        "American Express": "credit",
        "Diners Club": "credit",
        "Maestro": "debit",
    }.get(network)
    if len(digits) >= 12:
        result["luhn_valid"] = _luhn_ok(digits)
    result["reason"] = (
        "Network identified from the IIN range. Issuer bank lookup needs a "
        "licensed BIN database, which this project does not bundle."
    )
    return result
