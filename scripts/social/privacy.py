"""Keep captions and logs free of personal contact details."""

from __future__ import annotations

import re

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE_RE = re.compile(r"\b(?:\+?\d[\d\s().-]{7,}\d)\b")


def contains_private_details(text: str) -> bool:
    value = text or ""
    return bool(EMAIL_RE.search(value) or PHONE_RE.search(value))


def assert_public_text(text: str, *, label: str = "caption") -> str:
    cleaned = (text or "").strip()
    if contains_private_details(cleaned):
        raise ValueError(f"{label} contains private contact details")
    return cleaned
