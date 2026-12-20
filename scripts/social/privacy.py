"""Keep captions and logs free of personal contact details."""

from __future__ import annotations

import re

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
INTL_PHONE_RE = re.compile(r"(?<!\w)\+\d(?:[ \t().\/-]?\d){7,15}\b")
LOCAL_ZERO_PHONE_RE = re.compile(r"\b0\d{2,4}(?:[ \t().\/-]?\d){5,12}\b")
FORMATTED_PHONE_RE = re.compile(
    r"(?<!\w)(?:\(\d{2,5}\)[ \t.-]*\d{3,4}[ \t.-]*\d{3,5}|\d{3}[ \t.-]\d{3}[ \t.-]\d{4})\b"
)


def contains_private_details(text: str) -> bool:
    value = text or ""
    return bool(
        EMAIL_RE.search(value)
        or INTL_PHONE_RE.search(value)
        or LOCAL_ZERO_PHONE_RE.search(value)
        or FORMATTED_PHONE_RE.search(value)
    )


def assert_public_text(text: str, *, label: str = "caption") -> str:
    cleaned = (text or "").strip()
    if contains_private_details(cleaned):
        raise ValueError(f"{label} contains private contact details")
    return cleaned
