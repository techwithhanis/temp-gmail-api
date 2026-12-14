"""Gmail dot-trick and plus-tag alias generation utilities."""

from __future__ import annotations

import random
import re
from typing import List

_GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}
_LOCAL_VALID_RE = re.compile(r"^[a-zA-Z0-9.+]+$")


class AliasValidationError(ValueError):
    """Raised when an email address or generation parameter is invalid."""


def normalize_gmail_address(email: str) -> tuple[str, str]:
    """Validate and split a Gmail address into normalized (clean_local, domain).

    Gmail ignores dots and anything after '+' in the local part when routing.
    """
    raw = (email or "").strip().lower()
    if "@" not in raw or raw.count("@") != 1:
        raise AliasValidationError("A valid Gmail address is required.")

    local, domain = raw.split("@", 1)
    if domain not in _GMAIL_DOMAINS:
        raise AliasValidationError(
            "Only gmail.com and googlemail.com addresses are supported."
        )
    if not local or not _LOCAL_VALID_RE.match(local):
        raise AliasValidationError("Email local part contains invalid characters.")

    base_local = local.split("+", 1)[0].replace(".", "")
    if not base_local:
        raise AliasValidationError("Email username cannot be empty.")

    return base_local, domain


def _apply_dot_mask(local: str, mask: int) -> str:
    """Insert dots between characters according to bitmask."""
    parts = [local[0]]
    for idx in range(len(local) - 1):
        if mask & (1 << idx):
            parts.append(".")
        parts.append(local[idx + 1])
    return "".join(parts)


def generate_dot_aliases(
    email: str,
    count: int = 10,
    randomize: bool = False,
) -> List[str]:
    """Generate unique Gmail dot-trick aliases for a given Gmail address.

    Args:
        email: Base Gmail address (e.g., ``user@gmail.com``).
        count: Maximum number of aliases to return (1..500).
        randomize: If True, sample random unique bitmasks instead of sequential order.

    Returns:
        List of unique alias email strings.
    """
    if count < 1 or count > 500:
        raise AliasValidationError("count must be between 1 and 500.")

    base_local, domain = normalize_gmail_address(email)
    gaps = len(base_local) - 1
    if gaps == 0:
        return [f"{base_local}@{domain}"]

    max_variants = 1 << gaps
    target = min(count, max_variants)

    if randomize:
        if max_variants <= 10000:
            masks = random.sample(range(max_variants), target)
        else:
            seen: set[int] = set()
            masks = []
            while len(masks) < target:
                candidate = random.getrandbits(gaps)
                if candidate not in seen:
                    seen.add(candidate)
                    masks.append(candidate)
    else:
        masks = list(range(target))

    return [f"{_apply_dot_mask(base_local, m)}@{domain}" for m in masks]


def generate_plus_alias(email: str, tag: str | None = None) -> str:
    """Generate a Gmail '+tag' alias (e.g., ``user+shop01@gmail.com``)."""
    base_local, domain = normalize_gmail_address(email)
    clean_tag = re.sub(r"[^a-zA-Z0-9_-]", "", (tag or "").strip())
    if not clean_tag:
        clean_tag = f"tmp{random.randint(100000, 999999)}"
    return f"{base_local}+{clean_tag}@{domain}"
