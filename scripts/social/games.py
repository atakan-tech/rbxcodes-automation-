"""Load live Roblox codes and pick games that still have unpublished codes."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from paths import CATALOG_JSON, CODES_JSON, LIVE_CODES_URL, REPO_ROOT
from site_slugs import canonical_slug, fix_url

UA = "Mozilla/5.0 (rbxcodes-social-pipeline; +https://rbxcodes.online)"
MIN_ACTIVE_CODES = 3


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value: str | None) -> datetime | None:
    if not value or value in {"null", "None"}:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _http_json(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_catalog(root: Path | None = None) -> dict[str, dict]:
    path = (root or REPO_ROOT) / "config" / "games-catalog.json"
    if not path.exists():
        path = CATALOG_JSON
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {g["slug"]: g for g in data.get("games", []) if g.get("slug")}


def _normalize_game(raw: dict, catalog: dict[str, dict]) -> dict | None:
    slug = str(raw.get("slug") or raw.get("gameSlug") or "").strip()
    if not slug:
        return None
    cat = catalog.get(slug, {})
    codes = []
    for item in raw.get("codes") or []:
        if isinstance(item, str):
            code = item.strip()
            reward = ""
            added = ""
        else:
            code = str(item.get("code") or "").strip()
            reward = str(item.get("reward") or "").strip()
            added = str(item.get("addedAt") or item.get("firstSeenAt") or "")
            status = str(item.get("status") or "active")
            if status and status != "active":
                continue
        if not code:
            continue
        codes.append({"code": code, "reward": reward, "addedAt": added})
    if not codes:
        return None
    _name = raw.get("name") or raw.get("gameName") or cat.get("name") or slug.replace("-", " ").title()
    slug = canonical_slug(slug, _name, universe_id=raw.get("universeId") or cat.get("universeId"))
    return {
        "slug": slug,
        "name": _name,
        "universeId": raw.get("universeId") or cat.get("universeId"),
        "placeId": raw.get("placeId") or cat.get("placeId"),
        "codes": codes,
        "activeCount": int(raw.get("activeCount") or len(codes)),
        "url": fix_url(raw.get("url") or f"https://rbxcodes.online/codes/{slug}", _name),
    }


def games_from_repo_codes(root: Path | None = None) -> list[dict]:
    root = root or REPO_ROOT
    path = root / "data" / "codes.json"
    if not path.exists():
        path = CODES_JSON
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    catalog = load_catalog(root)
    grouped: dict[str, dict] = {}
    for row in data.get("codes") or []:
        if row.get("status") != "active":
            continue
        slug = row.get("gameSlug")
        if not slug:
            continue
        game = grouped.setdefault(
            slug,
            {
                "slug": slug,
                "name": row.get("gameName") or slug,
                "universeId": row.get("universeId"),
                "codes": [],
            },
        )
        game["codes"].append(
            {
                "code": row.get("code"),
                "reward": row.get("reward") or "",
                "addedAt": row.get("firstSeenAt") or "",
                "status": "active",
            }
        )
    out = []
    for raw in grouped.values():
        game = _normalize_game(raw, catalog)
        if game:
            out.append(game)
    return out


def load_games(root: Path | None = None, *, live: bool = True, fetcher=None) -> list[dict]:
    """Prefer the public site feed, then fall back to repo collector data."""
    root = root or REPO_ROOT
    catalog = load_catalog(root)
    games: list[dict] = []
    if live:
        try:
            payload = fetcher(LIVE_CODES_URL) if fetcher else _http_json(LIVE_CODES_URL)
            for raw in payload.get("games") or []:
                game = _normalize_game(raw, catalog)
                if game:
                    games.append(game)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
            games = []
    if not games:
        games = games_from_repo_codes(root)
    games.sort(key=lambda g: (-int(g.get("activeCount") or 0), g["name"].lower()))
    return games


def posted_codes_from_x_state(state: dict) -> dict[str, set[str]]:
    posted: dict[str, set[str]] = {}
    if not isinstance(state, dict):
        return posted
    games = state.get("games") if isinstance(state.get("games"), dict) else state
    for slug, value in games.items():
        if slug.startswith("_") or slug in {"channel", "posts", "updatedAt"}:
            continue
        if isinstance(value, list):
            posted[slug] = {str(c) for c in value}
        elif isinstance(value, dict):
            posted[slug] = {str(c) for c in value.get("codes") or []}
    return posted


def posted_codes_from_instagram_state(state: dict) -> dict[str, set[str]]:
    posted: dict[str, set[str]] = {}
    if not isinstance(state, dict):
        return posted
    for slug, value in state.items():
        if slug in {"channel", "posts", "updatedAt"}:
            continue
        if isinstance(value, dict):
            posted[slug] = {str(c) for c in value.get("codes") or []}
        elif isinstance(value, list):
            posted[slug] = {str(c) for c in value}
    return posted


def last_posted_at_from_instagram_state(state: dict) -> dict[str, datetime]:
    stamps: dict[str, datetime] = {}
    if not isinstance(state, dict):
        return stamps
    for slug, value in state.items():
        if not isinstance(value, dict):
            continue
        stamp = parse_time(value.get("postedAt"))
        if stamp:
            stamps[slug] = stamp
    return stamps


def posted_codes_from_tiktok_state(state: dict) -> dict[str, set[str]]:
    posted: dict[str, set[str]] = {}
    if not isinstance(state, dict):
        return posted
    for item in state.get("posts") or []:
        slug = str(item.get("slug") or "").strip()
        if not slug:
            continue
        posted.setdefault(slug, set()).update(str(c) for c in item.get("codes") or [])
    games = state.get("games")
    if isinstance(games, dict):
        for slug, value in games.items():
            if isinstance(value, dict):
                posted.setdefault(slug, set()).update(str(c) for c in value.get("codes") or [])
            elif isinstance(value, list):
                posted.setdefault(slug, set()).update(str(c) for c in value)
    return posted


def last_posted_at_from_tiktok_state(state: dict) -> dict[str, datetime]:
    stamps: dict[str, datetime] = {}
    if not isinstance(state, dict):
        return stamps
    for item in state.get("posts") or []:
        slug = str(item.get("slug") or "").strip()
        stamp = parse_time(item.get("postedAt") or item.get("at") or item.get("dueAt") or item.get("createdAt"))
        if slug and stamp:
            prev = stamps.get(slug)
            if prev is None or stamp > prev:
                stamps[slug] = stamp
    games = state.get("games")
    if isinstance(games, dict):
        for slug, value in games.items():
            if isinstance(value, dict):
                stamp = parse_time(value.get("postedAt"))
                if stamp:
                    prev = stamps.get(slug)
                    if prev is None or stamp > prev:
                        stamps[slug] = stamp
    return stamps


def new_codes(game: dict, posted: set[str]) -> list[str]:
    current = [c["code"] for c in game.get("codes") or []]
    posted_upper = {c.upper() for c in posted}
    return [code for code in current if code.upper() not in posted_upper]


def in_cooldown(slug: str, last_posted: dict[str, datetime], cooldown_days: int, now: datetime | None = None) -> bool:
    if cooldown_days <= 0:
        return False
    stamp = last_posted.get(slug)
    if not stamp:
        return False
    now = now or utc_now()
    return stamp >= now - timedelta(days=cooldown_days)


def select_games(
    games: list[dict],
    posted_codes: dict[str, set[str]],
    *,
    min_codes: int = MIN_ACTIVE_CODES,
    require_new: bool = True,
    cooldown_days: int = 0,
    last_posted: dict[str, datetime] | None = None,
    limit: int | None = None,
    now: datetime | None = None,
) -> list[dict]:
    chosen: list[dict] = []
    last_posted = last_posted or {}
    now = now or utc_now()
    for game in games:
        codes = game.get("codes") or []
        if len(codes) < min_codes:
            continue
        slug = game["slug"]
        if in_cooldown(slug, last_posted, cooldown_days, now=now):
            continue
        fresh = new_codes(game, posted_codes.get(slug, set()))
        if require_new and not fresh:
            continue
        item = dict(game)
        item["newCodes"] = fresh
        chosen.append(item)
        if limit is not None and len(chosen) >= limit:
            break
    return chosen


def mark_x_posted(state: dict, game: dict) -> dict:
    state = dict(state or {})
    codes = [c["code"] for c in game.get("codes") or []]
    existing = [str(c) for c in state.get(game["slug"], [])] if isinstance(state.get(game["slug"]), list) else []
    merged = list(dict.fromkeys(existing + codes))
    state[game["slug"]] = merged
    return state


def mark_instagram_posted(state: dict, game: dict, posted_at: str) -> dict:
    state = dict(state or {})
    state[game["slug"]] = {
        "codes": [c["code"] for c in game.get("codes") or []],
        "postedAt": posted_at,
    }
    return state


def mark_tiktok_posted(state: dict, game: dict, posted_at: str, post_id: str | None = None) -> dict:
    state = dict(state or {})
    posts = list(state.get("posts") or [])
    posts.insert(
        0,
        {
            "id": post_id or "",
            "status": "scheduled",
            "game": game.get("name"),
            "slug": game["slug"],
            "codes": [c["code"] for c in game.get("codes") or []],
            "postedAt": posted_at,
        },
    )
    state["posts"] = posts[:50]
    games = dict(state.get("games") or {})
    games[game["slug"]] = {
        "codes": [c["code"] for c in game.get("codes") or []],
        "postedAt": posted_at,
    }
    state["games"] = games
    return state
