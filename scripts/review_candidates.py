#!/usr/bin/env python3
"""Deterministic twice-daily review of Roblox primary-source code candidates.

Reads data/primary-source-candidates.json, re-fetches each candidate's official
Roblox source (game description or developer group shout), applies conservative
plausibility and context rules, and:
  - promotes clearly valid codes into data/codes.json (same live path as check_codes.py)
  - rejects clear false positives / expired / duplicate / truncated tokens
  - expires unconfirmed candidates older than --max-age-days (default: 14)
  - keeps borderline candidates with an explicit reviewReason
  - writes a concise summary log to reports/candidate-review-log.md
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.codes import merge_codes, normalize_code_key
from rbxlib.http import Client, HttpError
from rbxlib.io import load_json, write_json_if_semantic_change
from rbxlib.primary_sources import (
    AUTO_PROMOTE_TOKEN_RE,
    DATE_LIKE_RE,
    EXTRA_FALSE_POSITIVES,
    GROUP_DETAIL_URL,
    URL_OR_HANDLE_FRAGMENTS,
    candidate_to_code_found,
    fetch_games_batched,
)
from rbxlib.runtime import repo_root_from, utc_now
from rbxlib.schema import validate_changelog, validate_codes_document

STATE_FILE_NAME = "candidate-review-state.json"
STATE_RETENTION_DAYS = 60

SUPPORTED_SOURCE_TYPES = ("roblox_description", "roblox_group_shout")

# Words that are almost never valid standalone promo codes.
# Note: seasonal / launch words like CHRISTMAS, WINTER, RELEASE, WELCOME are NOT
# hard-rejected here because developers frequently use them as real codes; instead
# they require an explicit code declaration or active-code list section.
HARD_REJECT_WORDS = (EXTRA_FALSE_POSITIVES - {
    "christmas", "winter", "summer", "halloween", "release", "welcome",
    "new", "thankyou", "thanks", "valentine", "easter", "spring", "autumn", "fall",
}) | {
    "code", "codes", "redeem", "roblox", "discord", "trello", "twitter",
    "youtube", "tiktok", "http", "https", "www", "link", "join", "play",
    "game", "games", "group", "server", "controls", "warning", "disclaimer",
    "credits", "tutorial", "guide", "support", "supports", "mobile", "console",
    "tablet", "active", "expired", "working", "invalid", "none", "tba", "tbd",
    "the", "and", "for", "with", "from", "your", "our", "out", "now", "get",
    "use", "try", "all", "yes", "no", "here", "more", "soon", "today",
    "coming", "patch", "fixes", "info", "rules", "faq", "wiki", "help",
    "admin", "mod", "dev", "shop", "store", "trade", "pass", "gamepass",
    "free", "like", "likes", "update", "updates", "event", "events", "reward",
    "rewards", "bonus", "promo", "secret", "special",
}

# Ultra-short generic English words (3 letters, pure alpha) are too risky to auto-promote.
SHORT_GENERIC_WORDS = {
    "new", "fun", "win", "pro", "max", "top", "big", "lol", "omg", "wow",
    "hey", "bye", "day", "off", "vip", "box", "key", "pet", "gem", "one",
    "two", "six", "ten", "hot", "old", "bad", "end", "run", "fly", "hit",
}

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

GROUP_ID_RE = re.compile(r"/(?:groups|communities)/(\d+)")
EXPIRY_DATE_RE = re.compile(
    r"(?i)\b(?:valid\s+until|expires?(?:\s+on)?|ends?(?:\s+on)?|until)\s+"
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:[,\s]+(\d{4}))?"
)

NON_CODE_SECTION_RE = re.compile(
    r"(?im)(?:^|\n)\s*(?:[\W_]{0,4}\s*)?(?:"
    r"controls?|how\s+to\s+play|update\s+log|changelog|patch\s+notes|"
    r"warning|disclaimer|credits?|tags?|inspired\s+by|"
    r"(?:previous|expired|old|inactive)\s+codes?"
    r")\s*[:\-]"
)

ACTIVE_CODE_LIST_HEADER_RE = re.compile(
    r"(?im)(?:^|\n)[^\n]{0,65}?"
    r"(?:\b(?:working|active|free|new|current|redeem(?:able)?|all)\s+)?"
    r"(?:[-*\u2022|]{0,3}\s*)?"
    r"\bcodes?\b"
    r"(?:\s*(?:[-:=*\u2022|]+|\n)|\s+[A-Z0-9\"'\u201c\u201d])"
)

PREVIOUS_CODES_HEADER_RE = re.compile(
    r"(?i)\b(?:previous|prev|old|past)\s+codes?\s*[:=\-]?"
)

CODE_KEYWORD_RE = re.compile(r"(?i)\b(?:codes?|redeem(?:able)?|promo|coupons?)\b")


@dataclass(frozen=True)
class ReviewDecision:
    action: str  # "promote" | "reject" | "keep" | "expire"
    reason: str
    matched_context: str = ""


def parse_iso_utc(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def build_existing_codes_index(
    codes: list[dict] | None,
) -> tuple[set[tuple[int, str]], set[tuple[str, str]]]:
    by_uid: set[tuple[int, str]] = set()
    by_slug: set[tuple[str, str]] = set()
    for rec in codes or []:
        if not isinstance(rec, dict) or not rec.get("code"):
            continue
        ck = normalize_code_key(str(rec["code"]))
        if rec.get("universeId"):
            by_uid.add((int(rec["universeId"]), ck))
        if rec.get("gameSlug"):
            by_slug.add((str(rec["gameSlug"]).strip().casefold(), ck))
    return by_uid, by_slug


def build_expired_codes_index(expired_doc: dict | None) -> set[tuple[str, str]]:
    result: set[tuple[str, str]] = set()
    games = (expired_doc or {}).get("games")
    if not isinstance(games, dict):
        return result
    for slug, entries in games.items():
        if not isinstance(slug, str) or not isinstance(entries, list):
            continue
        slug_key = slug.strip().casefold()
        for entry in entries:
            if isinstance(entry, dict) and entry.get("code"):
                result.add((slug_key, normalize_code_key(str(entry["code"]))))
            elif isinstance(entry, str) and entry.strip():
                result.add((slug_key, normalize_code_key(entry)))
    return result


def extract_group_id(source_url: str | None) -> int | None:
    if not source_url:
        return None
    match = GROUP_ID_RE.search(str(source_url))
    return int(match.group(1)) if match else None


def _is_past_expiry_date(window: str, now_dt: datetime) -> bool:
    for match in EXPIRY_DATE_RE.finditer(window):
        month_name = match.group(1).casefold()
        month = MONTH_MAP.get(month_name)
        day = int(match.group(2))
        year = int(match.group(3)) if match.group(3) else now_dt.year
        if not month or not (1 <= day <= 31):
            continue
        try:
            exp_date = date(year, month, day)
        except ValueError:
            continue
        if exp_date < now_dt.date():
            if match.group(3) or (now_dt.date() - exp_date).days <= 300:
                return True
    return False


def _find_token_occurrences(text: str, code: str) -> list[tuple[int, int, bool]]:
    """Return (start, end, is_truncated) for every whole-token match of code in text."""
    esc = re.escape(code)
    pattern = re.compile(rf"(?<![A-Za-z0-9_\-]){esc}(?![A-Za-z0-9_])", re.IGNORECASE)
    results: list[tuple[int, int, bool]] = []
    for m in pattern.finditer(text):
        start, end = m.start(), m.end()
        tail = text[end:end + 4]
        truncated = False
        # Truncated version number or backslash escape (e.g. V1.2.0 or PET\1B)
        if re.match(r"^(?:\.[A-Za-z0-9]|\\)", tail):
            truncated = True
        # Truncated hyphenated code (e.g. UPDATE5-15MIN when code is UPDATE5)
        elif not code.endswith("-") and re.match(r"^-[A-Za-z0-9]", tail):
            truncated = True
        # Truncated exclamation code inside a comma-separated list (e.g. UPDATE5!, ...)
        elif not code.endswith("!") and re.match(r"^!,", tail):
            truncated = True
        results.append((start, end, truncated))
    return results


def _evaluate_occurrence(
    text: str,
    code: str,
    start: int,
    end: int,
    now_dt: datetime,
) -> tuple[str, str]:
    """Evaluate one non-truncated occurrence of code in live text."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    line = text[line_start:line_end]

    back_start = max(0, start - 280)
    fwd_end = min(len(text), end + 100)
    back_window = text[back_start:start]
    local_window = text[max(0, start - 90):fwd_end]

    esc = re.escape(code)
    q = "[\"'\\x60\\u201c\\u201d]?"
    b_end = r"(?=$|(?![A-Za-z0-9_\-\\])(?!\.[A-Za-z0-9]))"

    # 1. Hard negative checks on local window
    if re.search(
        rf"(?i)\b(?:floor|door|safe|pin|gate|vault|room|pass|zip|area|qr|access|invite|server|error|locker|keypad|elevator)\s+code\s*[:=\-]?\s*{q}{esc}{q}{b_end}",
        local_window,
    ):
        return "neg_non_promo", "non_promo_code_context"

    if re.search(
        rf"(?i)\bnext\s+codes?\s*(?:at|@|:|=|-)?\s*{q}{esc}{q}{b_end}",
        local_window,
    ) or re.search(
        rf"(?i)\b(?:new|another)\s+codes?\s*(?:at|@)\s*{q}{esc}{q}{b_end}",
        local_window,
    ):
        return "neg_milestone", "milestone_not_active_code"

    if re.search(
        rf"(?i)\b(?:expired|old|invalid|inactive|removed|patched)\s+(?:codes?\s*[:=\-]?\s*)?{q}{esc}{q}{b_end}",
        local_window,
    ) or re.search(
        rf"(?i){q}{esc}{q}\s*(?:\(|\[|-|:)?\s*\b(?:expired|invalid|old|inactive|removed)\b",
        local_window,
    ):
        return "neg_expired", "expired_in_source"

    if _is_past_expiry_date(line, now_dt) or _is_past_expiry_date(text[start:fwd_end], now_dt):
        return "neg_expired_date", "expired_date_in_source"

    # Trim backward window at the last non-code section break so unrelated earlier
    # sections don't bleed into this occurrence.
    last_break = None
    for bm in NON_CODE_SECTION_RE.finditer(back_window):
        last_break = bm
    section_back = back_window[last_break.start():] if last_break else back_window

    # Check if we're inside a "Previous Codes:" section
    if PREVIOUS_CODES_HEADER_RE.search(section_back):
        prev_matches = list(PREVIOUS_CODES_HEADER_RE.finditer(section_back))
        after_prev = section_back[prev_matches[-1].end():]
        if not ACTIVE_CODE_LIST_HEADER_RE.search(after_prev):
            return "borderline_previous", "previous_codes_section"

    # 2. Check positive code contexts
    matched_text = text[start:end]
    quote_chars = "\"'\x60\u201c\u201d"
    is_quoted = (
        start > 0
        and end < len(text)
        and text[start - 1] in quote_chars
        and text[end] in quote_chars
    )
    has_digit = any(c.isdigit() for c in code)
    has_sym = any(c in "_-!" for c in code)
    is_all_caps = code.upper() == code and any(c.isalpha() for c in code)
    is_short_generic = len(code) <= 3 and code.isalpha() and code.casefold() in SHORT_GENERIC_WORDS

    direct_patterns = (
        rf"(?i)\b(?:use|redeem|enter|try|claim)\s+(?:the\s+)?(?:(?:new|latest|active|free|working|bonus|secret|special|promo|gift)\s+)?codes?\s*(?:is|=|:|-|\u2013|\u2014|->|=>)?\s*{q}{esc}{q}{b_end}",
        rf"(?i)\b(?:new|latest|active|current|working|free|bonus|secret|special|promo|gift|[\d.]+[kmb]?\s+likes?)\s+codes?\s*[:=\-]?\s*{q}{esc}{q}{b_end}",
        rf"(?i)\bcodes?\s*(?:is|are|=|:|-|\u2013|\u2014|->|=>)\s*{q}{esc}{q}{b_end}",
        rf"(?i)(?:^|\s)!code\s+{esc}{b_end}",
    )
    is_direct = any(re.search(pat, local_window) for pat in direct_patterns)

    in_code_list = False
    if ACTIVE_CODE_LIST_HEADER_RE.search(section_back):
        if not (last_break and not ACTIVE_CODE_LIST_HEADER_RE.search(section_back[last_break.end():])):
            in_code_list = True

    if is_direct or in_code_list:
        if is_short_generic:
            return "borderline_short", "short_generic_word"
        strong_format = (
            (is_all_caps and len(code) >= 4)
            or (has_digit or has_sym)
            or (is_quoted and len(code) >= 4)
            or (matched_text == code and any(c.isupper() for c in code) and len(code) >= 5 and is_direct)
        )
        if strong_format:
            return "promote", "verified_live_code_context"
        return "weak_context", "ambiguous_token_format"

    wide_window = text[max(0, start - 300):min(len(text), end + 150)]
    if CODE_KEYWORD_RE.search(wide_window):
        return "weak_context", "ambiguous_code_context"
    return "no_context", "no_code_context_in_source"


def classify_candidate(
    candidate: dict[str, Any],
    live_text: str | None,
    *,
    existing_by_uid: set[tuple[int, str]],
    existing_by_slug: set[tuple[str, str]],
    expired_by_slug: set[tuple[str, str]],
    now_dt: datetime,
    max_age_days: int = 14,
) -> ReviewDecision:
    """Deterministically decide whether to promote, reject, keep, or expire a candidate."""
    if not isinstance(candidate, dict):
        return ReviewDecision("reject", "malformed_candidate")

    # 1. Age expiration check
    first_seen_dt = parse_iso_utc(candidate.get("firstSeenAt")) or parse_iso_utc(candidate.get("detectedAt"))
    if first_seen_dt is not None and (now_dt - first_seen_dt) > timedelta(days=max_age_days):
        return ReviewDecision("expire", f"expired_unconfirmed_{max_age_days}d")

    code = str(candidate.get("code") or "").strip()
    slug_key = str(candidate.get("slug") or "").strip().casefold()
    uid = int(candidate.get("universeId") or 0)
    norm_code = normalize_code_key(code)

    # 2. Duplicate / known expired check
    if norm_code:
        if (uid and (uid, norm_code) in existing_by_uid) or (slug_key and (slug_key, norm_code) in existing_by_slug):
            return ReviewDecision("reject", "already_in_codes_json")
        if slug_key and (slug_key, norm_code) in expired_by_slug:
            return ReviewDecision("reject", "already_in_expired_codes")

    # 3. Token hygiene
    if len(code) < 3 or len(code) > 24 or not AUTO_PROMOTE_TOKEN_RE.match(code):
        return ReviewDecision("reject", "invalid_token_format")
    if code.isdigit() or DATE_LIKE_RE.match(code):
        return ReviewDecision("reject", "numeric_or_date_token")

    low = code.casefold()
    if any(frag in low for frag in URL_OR_HANDLE_FRAGMENTS):
        return ReviewDecision("reject", "url_or_handle_token")
    if low in HARD_REJECT_WORDS:
        return ReviewDecision("reject", "stopword_token")

    has_upper = any(c.isupper() for c in code)
    has_digit = any(c.isdigit() for c in code)
    has_sym = any(c in "_-!" for c in code)
    if not (has_upper or has_digit or has_sym):
        return ReviewDecision("reject", "weak_lowercase_token")

    # 4. Source support & live presence
    source_type = str(candidate.get("sourceType") or "")
    if source_type not in SUPPORTED_SOURCE_TYPES:
        return ReviewDecision("keep", "unsupported_source_type")
    if live_text is None:
        return ReviewDecision("keep", "source_fetch_failed")

    occurrences = _find_token_occurrences(live_text, code)
    if not occurrences:
        return ReviewDecision("reject", "not_present_in_live_source")

    valid_occurrences = [(s, e) for s, e, trunc in occurrences if not trunc]
    if not valid_occurrences:
        return ReviewDecision("reject", "truncated_token")

    # 5. Evaluate every non-truncated occurrence
    verdicts: list[tuple[str, str, int, int]] = []
    for s, e in valid_occurrences:
        verdict, detail = _evaluate_occurrence(live_text, code, s, e, now_dt)
        verdicts.append((verdict, detail, s, e))

    # Promote if any occurrence is a clean verified code declaration/list entry
    for verdict, detail, s, e in verdicts:
        if verdict == "promote":
            ctx = re.sub(r"\s+", " ", live_text[max(0, s - 60):min(len(live_text), e + 60)]).strip()
            return ReviewDecision("promote", detail, ctx)

    # Borderline signals take precedence over generic rejection when ambiguous
    for verdict, detail, _, _ in verdicts:
        if verdict in ("borderline_previous", "borderline_short"):
            return ReviewDecision("keep", detail)

    # Explicit negative contexts
    for neg in ("neg_non_promo", "neg_milestone", "neg_expired", "neg_expired_date"):
        for verdict, detail, _, _ in verdicts:
            if verdict == neg:
                return ReviewDecision("reject", detail)

    # If any occurrence had a nearby code keyword, keep as borderline; otherwise reject
    for verdict, detail, _, _ in verdicts:
        if verdict == "weak_context":
            return ReviewDecision("keep", detail)

    return ReviewDecision("reject", "no_code_context_in_source")


def fetch_live_sources(
    candidates: list[dict[str, Any]],
    *,
    pause: float = 0.25,
) -> tuple[dict[int, str], dict[int, str]]:
    """Re-fetch official Roblox descriptions and group shouts for all candidates."""
    client = Client(pause=pause)
    desc_uids = sorted({
        int(c["universeId"])
        for c in candidates
        if c.get("sourceType") == "roblox_description" and c.get("universeId")
    })
    group_ids = sorted({
        gid
        for c in candidates
        if c.get("sourceType") == "roblox_group_shout"
        for gid in [extract_group_id(c.get("sourceUrl"))]
        if gid
    })

    descriptions: dict[int, str] = {}
    if desc_uids:
        rows, _ = fetch_games_batched(client, desc_uids, batch_size=50, on_error=print)
        for uid, row in rows.items():
            descriptions[int(uid)] = str(row.get("description") or "")

    shouts: dict[int, str] = {}
    for gid in group_ids:
        try:
            payload = client.get_json(GROUP_DETAIL_URL.format(group_id=gid))
            if isinstance(payload, dict):
                shout = payload.get("shout")
                body = shout.get("body") if isinstance(shout, dict) else ""
                shouts[gid] = str(body or "")
        except (HttpError, TimeoutError, OSError, ValueError) as exc:
            print(f"group shout fetch failed (group={gid}): {exc}")
        client.pause_between()

    return descriptions, shouts


def _candidate_state_key(candidate: dict[str, Any]) -> str:
    uid = int(candidate.get("universeId") or 0)
    code_key = normalize_code_key(str(candidate.get("code") or ""))
    return f"{uid}:{code_key}"


def _prune_state(state: dict[str, Any], now_dt: datetime) -> dict[str, Any]:
    rejected = state.get("rejected")
    if not isinstance(rejected, dict):
        return {"generatedAt": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "rejected": {}}
    cutoff = now_dt - timedelta(days=STATE_RETENTION_DAYS)
    cleaned: dict[str, dict[str, str]] = {}
    for key, info in rejected.items():
        if not isinstance(info, dict):
            continue
        ts = parse_iso_utc(info.get("at"))
        if ts is None or ts >= cutoff:
            cleaned[key] = info
    return {
        "generatedAt": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rejected": dict(sorted(cleaned.items())),
    }


def render_review_log(
    *,
    now: str,
    dry_run: bool,
    total_input: int,
    promoted: list[tuple[dict[str, Any], ReviewDecision]],
    rejected: list[tuple[dict[str, Any], ReviewDecision]],
    kept: list[tuple[dict[str, Any], ReviewDecision]],
    expired: list[tuple[dict[str, Any], ReviewDecision]],
) -> str:
    mode = "DRY RUN" if dry_run else "LIVE"
    lines = [
        "# Candidate Review Log",
        "",
        f"- **Timestamp (UTC):** {now}",
        f"- **Mode:** {mode}",
        f"- **Input candidates:** {total_input}",
        f"- **Promoted:** {len(promoted)}",
        f"- **Rejected:** {len(rejected)}",
        f"- **Kept (borderline):** {len(kept)}",
        f"- **Expired (>14d):** {len(expired)}",
        "",
    ]

    if promoted:
        lines.extend([
            "## Promoted Codes",
            "",
            "| Game | Slug | Code | Source | Reason |",
            "| --- | --- | --- | --- | --- |",
        ])
        for cand, dec in promoted:
            game = str(cand.get("game") or "").replace("|", "/")
            slug = str(cand.get("slug") or "")
            code = str(cand.get("code") or "")
            src = str(cand.get("sourceType") or "")
            lines.append(f"| {game} | \x60{slug}\x60 | \x60{code}\x60 | \x60{src}\x60 | \x60{dec.reason}\x60 |")
        lines.append("")

    if rejected:
        reason_counts: dict[str, int] = {}
        for _, dec in rejected:
            reason_counts[dec.reason] = reason_counts.get(dec.reason, 0) + 1
        lines.append("## Rejected Summary")
        lines.append("")
        for reason, count in sorted(reason_counts.items(), key=lambda x: (-x[1], x[0])):
            lines.append(f"- \x60{reason}\x60: {count}")
        lines.append("")

    if kept:
        lines.extend([
            "## Kept (Borderline)",
            "",
            "| Slug | Code | Reason |",
            "| --- | --- | --- |",
        ])
        for cand, dec in kept[:30]:
            lines.append(f"| \x60{cand.get('slug', '')}\x60 | \x60{cand.get('code', '')}\x60 | \x60{dec.reason}\x60 |")
        if len(kept) > 30:
            lines.append(f"| ... | ... | +{len(kept) - 30} more |")
        lines.append("")

    if expired:
        lines.append(f"## Expired ({len(expired)})")
        lines.append("")
        for cand, dec in expired[:20]:
            lines.append(f"- \x60{cand.get('slug', '')}\x60 / \x60{cand.get('code', '')}\x60 ({dec.reason})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _is_within_recheck_cooldown(
    candidate: dict[str, Any],
    now_dt: datetime,
    recheck_minutes: int,
) -> bool:
    if recheck_minutes <= 0:
        return False
    last_dt = parse_iso_utc(candidate.get("lastReviewedAt"))
    if last_dt is None:
        return False
    return (now_dt - last_dt) < timedelta(minutes=recheck_minutes)


def run_review(
    root: Path,
    *,
    dry_run: bool = False,
    max_age_days: int = 14,
    recheck_minutes: int = 60,
    no_fetch: bool = False,
    now: str | None = None,
    live_descriptions: dict[int, str] | None = None,
    live_shouts: dict[int, str] | None = None,
) -> dict[str, Any]:
    now_str = now or utc_now()
    now_dt = parse_iso_utc(now_str) or datetime.now(timezone.utc)
    data_dir = root / "data"
    reports_dir = root / "reports"

    cand_path = data_dir / "primary-source-candidates.json"
    codes_path = data_dir / "codes.json"
    changelog_path = data_dir / "codes-changelog.json"
    expired_path = data_dir / "expired-codes.json"
    state_path = data_dir / STATE_FILE_NAME
    log_path = reports_dir / "candidate-review-log.md"

    cand_doc = load_json(cand_path, {"candidates": []})
    candidates = list(cand_doc.get("candidates") or [])
    codes_doc = load_json(codes_path, {"codes": [], "checkedGames": {}})
    expired_doc = load_json(expired_path, {"games": {}})
    state_doc = _prune_state(load_json(state_path, {"rejected": {}}), now_dt)

    existing_by_uid, existing_by_slug = build_existing_codes_index(codes_doc.get("codes") or [])
    expired_by_slug = build_expired_codes_index(expired_doc)

    # Determine which candidates actually need a live Roblox API re-fetch this run.
    due_candidates: list[dict[str, Any]] = []
    cooldown_keys: set[int] = set()
    for idx, cand in enumerate(candidates):
        if _is_within_recheck_cooldown(cand, now_dt, recheck_minutes):
            # Still allow local-only expiry or duplicate checks without hitting the API
            first_seen_dt = parse_iso_utc(cand.get("firstSeenAt")) or parse_iso_utc(cand.get("detectedAt"))
            is_expired = first_seen_dt is not None and (now_dt - first_seen_dt) > timedelta(days=max_age_days)
            code_k = normalize_code_key(str(cand.get("code") or ""))
            uid_i = int(cand.get("universeId") or 0)
            slug_k = str(cand.get("slug") or "").strip().casefold()
            is_known = bool(code_k) and (
                (uid_i and (uid_i, code_k) in existing_by_uid)
                or (slug_k and (slug_k, code_k) in existing_by_slug)
                or (slug_k and (slug_k, code_k) in expired_by_slug)
            )
            if not is_expired and not is_known:
                cooldown_keys.add(idx)
                continue
        due_candidates.append(cand)

    if live_descriptions is not None or live_shouts is not None:
        descriptions = dict(live_descriptions or {})
        shouts = dict(live_shouts or {})
    elif no_fetch or not due_candidates:
        descriptions = {}
        shouts = {}
    else:
        descriptions, shouts = fetch_live_sources(due_candidates)

    promoted: list[tuple[dict[str, Any], ReviewDecision]] = []
    rejected: list[tuple[dict[str, Any], ReviewDecision]] = []
    kept: list[tuple[dict[str, Any], ReviewDecision]] = []
    expired: list[tuple[dict[str, Any], ReviewDecision]] = []
    skipped_cooldown = 0
    seen_promoted: set[tuple[int, str]] = set()

    for idx, cand in enumerate(candidates):
        if idx in cooldown_keys:
            skipped_cooldown += 1
            kept.append((dict(cand), ReviewDecision("keep", str(cand.get("reviewReason") or "cooldown_deferred"))))
            continue

        source_type = str(cand.get("sourceType") or "")
        live_text: str | None = None
        if no_fetch and live_descriptions is None and live_shouts is None:
            live_text = str(cand.get("snippet") or "")
        elif source_type == "roblox_description":
            uid = int(cand.get("universeId") or 0)
            live_text = descriptions.get(uid)
        elif source_type == "roblox_group_shout":
            gid = extract_group_id(cand.get("sourceUrl"))
            live_text = shouts.get(gid) if gid else None

        decision = classify_candidate(
            cand,
            live_text,
            existing_by_uid=existing_by_uid,
            existing_by_slug=existing_by_slug,
            expired_by_slug=expired_by_slug,
            now_dt=now_dt,
            max_age_days=max_age_days,
        )

        if decision.action == "promote":
            key = (int(cand.get("universeId") or 0), normalize_code_key(str(cand.get("code") or "")))
            if key in seen_promoted:
                rejected.append((cand, ReviewDecision("reject", "duplicate_in_batch")))
                continue
            seen_promoted.add(key)
            promoted.append((cand, decision))
        elif decision.action == "reject":
            rejected.append((cand, decision))
            state_doc["rejected"][_candidate_state_key(cand)] = {
                "at": now_str,
                "reason": decision.reason,
                "slug": str(cand.get("slug") or ""),
                "code": str(cand.get("code") or ""),
            }
        elif decision.action == "expire":
            expired.append((cand, decision))
            state_doc["rejected"][_candidate_state_key(cand)] = {
                "at": now_str,
                "reason": decision.reason,
                "slug": str(cand.get("slug") or ""),
                "code": str(cand.get("code") or ""),
            }
        else:
            updated = dict(cand)
            if not updated.get("firstSeenAt") and updated.get("detectedAt"):
                updated["firstSeenAt"] = updated["detectedAt"]
            updated["reviewReason"] = decision.reason
            updated["lastReviewedAt"] = now_str
            kept.append((updated, decision))

    log_md = render_review_log(
        now=now_str,
        dry_run=dry_run,
        total_input=len(candidates),
        promoted=promoted,
        rejected=rejected,
        kept=kept,
        expired=expired,
    )

    wrote_codes = False
    wrote_candidates = False
    wrote_state = False

    if not dry_run:
        if promoted:
            promoted_found = [candidate_to_code_found(c) for c, _ in promoted]
            merged_codes, changelog = merge_codes(
                codes_doc.get("codes") or [],
                promoted_found,
                checked_universe_ids=set(),
                checked_feed_urls=set(),
                checked_feed_universe_ids=set(),
                now=now_str,
            )
            checked_games = dict(codes_doc.get("checkedGames") or {})
            for cand, _ in promoted:
                slug = str(cand.get("slug") or "").strip().lower()
                if slug:
                    checked_games[slug] = now_str
            checked_games = dict(sorted(checked_games.items()))

            new_codes_doc = {
                "generatedAt": now_str,
                "checkedGames": checked_games,
                "codes": merged_codes,
            }
            new_changelog_doc = {
                "generatedAt": now_str,
                "discovered": changelog["discovered"],
                "removed": changelog["removed"],
            }
            errors = validate_codes_document(new_codes_doc) + validate_changelog(new_changelog_doc)
            if errors:
                raise ValueError(f"Refusing to write invalid codes JSON: {'; '.join(errors)}")
            wrote_codes = write_json_if_semantic_change(codes_path, new_codes_doc)
            write_json_if_semantic_change(changelog_path, new_changelog_doc)

        kept_list = [c for c, _ in kept]
        new_cand_doc = {
            "generatedAt": now_str,
            "count": len(kept_list),
            "autoPromotedCount": int(cand_doc.get("autoPromotedCount") or 0),
            "candidates": kept_list,
        }
        wrote_candidates = write_json_if_semantic_change(cand_path, new_cand_doc)
        wrote_state = write_json_if_semantic_change(state_path, state_doc)

        # Only write the markdown log when data actually changed (or log doesn't exist yet),
        # so 15-minute no-op runs produce zero git diff and zero commits.
        if wrote_codes or wrote_candidates or wrote_state or not log_path.exists():
            reports_dir.mkdir(parents=True, exist_ok=True)
            log_path.write_text(log_md, encoding="utf-8")

    return {
        "now": now_str,
        "dryRun": dry_run,
        "totalInput": len(candidates),
        "promotedCount": len(promoted),
        "rejectedCount": len(rejected),
        "keptCount": len(kept),
        "expiredCount": len(expired),
        "promoted": [(c.get("slug"), c.get("code"), d.reason) for c, d in promoted],
        "rejected": [(c.get("slug"), c.get("code"), d.reason) for c, d in rejected],
        "kept": [(c.get("slug"), c.get("code"), d.reason) for c, d in kept],
        "expired": [(c.get("slug"), c.get("code"), d.reason) for c, d in expired],
        "wroteCodes": wrote_codes,
        "wroteCandidates": wrote_candidates,
        "skippedCooldownCount": skipped_cooldown,
        "wroteState": wrote_state,
        "logMarkdown": log_md,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="Repository root")
    parser.add_argument("--dry-run", action="store_true", help="Classify without writing files")
    parser.add_argument("--max-age-days", type=int, default=14, help="Expire unconfirmed candidates older than N days")
    parser.add_argument("--recheck-minutes", type=int, default=60, help="Skip live re-fetch for candidates reviewed within N minutes")
    parser.add_argument("--no-fetch", action="store_true", help="Skip live Roblox API fetches (for offline testing)")
    args = parser.parse_args(argv)

    root = args.root or repo_root_from(__file__)
    result = run_review(
        root,
        dry_run=args.dry_run,
        max_age_days=args.max_age_days,
        recheck_minutes=args.recheck_minutes,
        no_fetch=args.no_fetch,
    )
    print(
        f"candidate_review mode={'dry-run' if result['dryRun'] else 'live'} "
        f"input={result['totalInput']} promoted={result['promotedCount']} "
        f"rejected={result['rejectedCount']} kept={result['keptCount']} "
        f"expired={result['expiredCount']}"
    )
    if result["promoted"]:
        print("Promoted:")
        for slug, code, reason in result["promoted"]:
            print(f"  + {slug}: {code} ({reason})")
    if result["rejected"]:
        print("Rejected:")
        for slug, code, reason in result["rejected"]:
            print(f"  - {slug}: {code} ({reason})")
    if result["kept"]:
        print("Kept (borderline):")
        for slug, code, reason in result["kept"]:
            print(f"  ? {slug}: {code} ({reason})")
    if result["expired"]:
        print("Expired:")
        for slug, code, reason in result["expired"]:
            print(f"  x {slug}: {code} ({reason})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
