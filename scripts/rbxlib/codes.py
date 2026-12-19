"""Extract Roblox codes that a source actually published.

Nothing in here invents a code. A token is kept only when the text labels it
as a code, or when it sits in a short "codes" block under such a heading.
"""

from __future__ import annotations

import re

STOPWORDS = {
    "the",
    "and",
    "for",
    "you",
    "new",
    "code",
    "codes",
    "this",
    "that",
    "with",
    "from",
    "your",
    "have",
    "http",
    "https",
    "www",
    "com",
    "roblox",
    "game",
    "games",
    "update",
    "active",
    "expired",
    "invalid",
    "here",
    "not",
    "are",
    "was",
    "but",
    "all",
    "use",
    "redeem",
    "enter",
    "free",
    "just",
    "fun",
}

TOKEN = r"[A-Za-z0-9][A-Za-z0-9_\-]{2,31}"
TOKEN_RE = re.compile(rf"^{TOKEN}$")
EXPIRED_RE = re.compile(r"(?i)\b(expired|invalid|no longer works|patched out|old code)\b")
HEADING_RE = re.compile(
    r"(?i)^[^\w]*((?:active|working|new|expired|old|invalid)\s+)?codes?[^\w]*$"
)
LABELED_RE = re.compile(
    rf"(?i)^(?:(?P<flag>expired|old|invalid)\s+)?codes?\s*[:\-]\s*(?P<rest>.+)$"
)
USE_RE = re.compile(
    rf"(?i)\b(?:use|redeem|enter)\s+(?:the\s+)?code\s+(?P<code>{TOKEN})"
    rf"(?:\s+(?:for|gives?|to\s+get)\s+(?P<reward>.+?))?[.!]?\s*$"
)
BANG_RE = re.compile(rf"(?i)(?:^|\s)!code\s+(?P<code>{TOKEN})\b")
SEGMENT_RE = re.compile(
    rf"^(?P<code>{TOKEN})(?:\s*[-:\u2014|]\s*(?P<reward>.+?)|\s*\((?P<paren>[^)]+)\))?\s*$"
)


def looks_like_code(token: str, *, explicit: bool) -> bool:
    if not token or not TOKEN_RE.match(token):
        return False
    if token.casefold() in STOPWORDS:
        return False
    has_signal = any(char.isdigit() or char in "_-" or char.isupper() for char in token)
    if has_signal:
        return True
    return explicit and len(token) >= 4


def clean_reward(reward: str | None) -> str:
    if not reward:
        return ""
    text = reward.strip().strip(" .;|-")
    text = re.sub(r"(?i)\s*[\(\[]\s*(expired|invalid)\s*[\)\]]\s*$", "", text).strip(" .;")
    text = re.sub(r"(?i)\s+\b(expired|invalid)\b\s*$", "", text).strip(" .;")
    if not text or text.casefold() in STOPWORDS:
        return ""
    return text


def _status(segment: str, forced: bool) -> str:
    if forced or EXPIRED_RE.search(segment):
        return "expired"
    return "active"


def parse_segment(segment: str, forced_expired: bool = False):
    segment = segment.strip()
    if not segment:
        return None
    match = SEGMENT_RE.match(segment)
    if not match:
        return None
    code = match.group("code")
    if not looks_like_code(code, explicit=True):
        return None
    reward = match.group("reward") or match.group("paren") or ""
    return {
        "code": code,
        "reward": clean_reward(reward),
        "status": _status(segment, forced_expired),
    }


def split_segments(text: str) -> list[str]:
    parts = re.split(r",\s*", text.strip())
    segments: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        first = re.match(rf"({TOKEN})\b", part)
        token = first.group(1) if first else ""
        if segments and not looks_like_code(token, explicit=False):
            segments[-1] = segments[-1] + ", " + part
        else:
            segments.append(part)
    return segments


def _add_use_or_bang(found: list[dict], line: str) -> bool:
    use = USE_RE.search(line)
    if use and looks_like_code(use.group("code"), explicit=True):
        found.append(
            {
                "code": use.group("code"),
                "reward": clean_reward(use.group("reward") or ""),
                "status": _status(line, False),
            }
        )
        return True
    bang = BANG_RE.search(line)
    if bang and looks_like_code(bang.group("code"), explicit=True):
        found.append(
            {
                "code": bang.group("code"),
                "reward": "",
                "status": _status(line, False),
            }
        )
        return True
    return False


def extract_codes(text: str | None) -> list[dict]:
    if not text:
        return []
    found: list[dict] = []
    in_block = False
    block_expired = False
    for raw_line in str(text).splitlines() or [str(text)]:
        line = raw_line.strip()
        if not line:
            in_block = False
            block_expired = False
            continue
        labeled = LABELED_RE.match(line)
        if labeled:
            forced = bool(labeled.group("flag"))
            for segment in split_segments(labeled.group("rest")):
                parsed = parse_segment(segment, forced)
                if parsed:
                    found.append(parsed)
            in_block = False
            continue
        if _add_use_or_bang(found, line):
            in_block = False
            continue
        if HEADING_RE.match(line):
            in_block = True
            block_expired = bool(re.search(r"(?i)\b(expired|old|invalid)\b", line))
            continue
        if in_block:
            stripped = re.sub(r"^[\-\*\u2022]+\s*", "", line)
            parsed = parse_segment(stripped, block_expired)
            if parsed:
                found.append(parsed)
    return _dedupe(found)


TRAILING_PUNCT_RE = re.compile(r"[\s!?.,]+$")


def normalize_code_key(code: str | None) -> str:
    """Normalize a code for case- and trailing-punctuation-insensitive deduplication."""
    return TRAILING_PUNCT_RE.sub("", str(code or "").strip()).strip().casefold()


def _dedupe(items: list[dict]) -> list[dict]:
    order: list[str] = []
    by_key: dict[str, dict] = {}
    for item in items:
        key = normalize_code_key(item["code"])
        if not key:
            continue
        if key not in by_key:
            by_key[key] = dict(item)
            order.append(key)
            continue
        current = by_key[key]
        if item["status"] == "expired":
            current["status"] = "expired"
        if item.get("reward") and not current.get("reward"):
            current["reward"] = item["reward"]
        if not any(char.isupper() for char in current["code"]) and any(
            char.isupper() for char in item["code"]
        ):
            current["code"] = item["code"]
    return [by_key[key] for key in order]


def _code_key(universe_id, code: str):
    return (int(universe_id), normalize_code_key(code))


def _trailing_punct_len(code: str) -> int:
    m = TRAILING_PUNCT_RE.search(str(code or ""))
    return len(m.group(0)) if m else 0


def _prefer_case(existing: str, new: str) -> str:
    if _trailing_punct_len(new) < _trailing_punct_len(existing):
        return new
    if _trailing_punct_len(existing) < _trailing_punct_len(new):
        return existing
    if any(char.isupper() for char in existing):
        return existing
    if any(char.isupper() for char in new):
        return new
    return existing


def _is_official_source(url: str | None) -> bool:
    return "roblox.com/games/" in (url or "")


def _merged_status(items: list[dict], official: list[dict]) -> str:
    pool = official or items
    if official:
        if any(item["status"] == "expired" for item in official):
            return "expired"
        return "active"
    if any(item["status"] == "expired" for item in pool):
        return "expired"
    if any(item["status"] == "active" for item in pool):
        return "active"
    return "unverified"


def _first_reward(official: list[dict], items: list[dict]) -> str:
    for pool in (official, items):
        for item in pool:
            if item.get("reward"):
                return item["reward"]
    return ""


def _record_fields(record: dict) -> dict:
    out = {
        "gameSlug": record["gameSlug"],
        "gameName": record["gameName"],
        "universeId": int(record["universeId"]),
        "code": record["code"],
        "reward": record.get("reward") or "",
        "status": record["status"],
        "sourceUrl": record["sourceUrl"],
        "firstSeenAt": record["firstSeenAt"],
        "lastCheckedAt": record["lastCheckedAt"],
    }
    if record.get("source"):
        out["source"] = str(record["source"])
    return out


def merge_codes(
    existing,
    found,
    *,
    checked_universe_ids,
    checked_feed_urls,
    now: str,
    checked_feed_universe_ids=None,
):
    """Merge newly observed codes into the stored list.

    A code is marked expired only when its source was successfully checked
    this run and no longer publishes it. A failed request leaves the old
    record untouched. Codes that were already expired stay in the file and
    are not reported as removed again.
    """
    del checked_feed_urls  # accepted for callers; feed coverage is by universe
    checked_universe_ids = {int(item) for item in checked_universe_ids}
    feed_universes = {int(item) for item in (checked_feed_universe_ids or [])}

    current = []
    index = {}
    for record in existing:
        item = _record_fields(record)
        key = _code_key(item["universeId"], item["code"])
        if key in index:
            prev = index[key]
            prev["code"] = _prefer_case(prev["code"], item["code"])
            if item.get("reward") and not prev.get("reward"):
                prev["reward"] = item["reward"]
            if item.get("source") and not prev.get("source"):
                prev["source"] = item["source"]
            if item.get("status") == "active" and prev.get("status") != "active":
                prev["status"] = "active"
            if item.get("firstSeenAt") and (not prev.get("firstSeenAt") or item["firstSeenAt"] < prev["firstSeenAt"]):
                prev["firstSeenAt"] = item["firstSeenAt"]
            if item.get("lastCheckedAt") and (not prev.get("lastCheckedAt") or item["lastCheckedAt"] > prev["lastCheckedAt"]):
                prev["lastCheckedAt"] = item["lastCheckedAt"]
            continue
        index[key] = item
        current.append(item)

    grouped: dict[tuple, list] = {}
    for item in found:
        grouped.setdefault(_code_key(item["universeId"], item["code"]), []).append(item)

    discovered = []
    seen = set()
    for key, items in grouped.items():
        official = [item for item in items if item.get("official")]
        status = _merged_status(items, official)
        reward = _first_reward(official, items)
        base = official[0] if official else items[0]
        seen.add(key)
        if key in index:
            record = index[key]
            record["lastCheckedAt"] = now
            record["status"] = status
            if reward:
                record["reward"] = reward
            if official:
                record["sourceUrl"] = official[0]["sourceUrl"]
                record["code"] = _prefer_case(record["code"], official[0]["code"])
            if base.get("source") and not record.get("source"):
                record["source"] = str(base["source"])
            continue
        # Never auto-add an unconfirmed single-source non-official code with no reward
        if not official and not (reward or base.get("reward")):
            distinct_sources = {
                str(it.get("sourceUrl") or it.get("source") or "").strip().casefold()
                for it in items
                if str(it.get("sourceUrl") or it.get("source") or "").strip()
            }
            if len(distinct_sources) < 2:
                continue
        preferred_code = base["code"]
        for cand in (official or items)[1:]:
            preferred_code = _prefer_case(preferred_code, cand["code"])
        record = {
            "gameSlug": base["gameSlug"],
            "gameName": base["gameName"],
            "universeId": int(base["universeId"]),
            "code": preferred_code,
            "reward": reward or base.get("reward") or "",
            "status": status,
            "sourceUrl": base["sourceUrl"],
            "firstSeenAt": now,
            "lastCheckedAt": now,
        }
        if base.get("source"):
            record["source"] = str(base["source"])
        index[key] = record
        current.append(record)
        discovered.append(dict(record))

    removed = []
    for record in current:
        key = _code_key(record["universeId"], record["code"])
        if key in seen:
            continue
        official = _is_official_source(record.get("sourceUrl"))
        checked = record["universeId"] in checked_universe_ids if official else (
            record["universeId"] in feed_universes
        )
        if not checked:
            continue
        record["lastCheckedAt"] = now
        if record["status"] != "expired":
            record["status"] = "expired"
            removed.append(dict(record))

    sort_key = lambda record: (record["gameSlug"], record["code"].casefold())
    current.sort(key=sort_key)
    discovered.sort(key=sort_key)
    removed.sort(key=sort_key)
    return current, {"discovered": discovered, "removed": removed}
