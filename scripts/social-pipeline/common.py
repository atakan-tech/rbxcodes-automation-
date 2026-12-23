#!/usr/bin/env python3
"""Shared data, URL, image, and 3-day per-platform dedupe helpers for social pipelines (stdlib only)."""
import json, os, re, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from site_slugs import canonical_slug

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOG_PATH = os.path.join(HERE, "social_posts_log.json")
CODES_URL = "https://raw.githubusercontent.com/atakan-tech/rbxcodes-automation-/main/data/codes.json"
SITE_BASE = "https://rbxcodes.online"
UA = "rbxcodes-social-pipeline/1.0 (+https://rbxcodes.online)"
DEDUP_DAYS = 3
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
STR_QUOTES = ('"', "'", chr(96))

POPULAR = {
    "blox-fruits", "rivals", "dress-to-impress", "fisch", "adopt-me",
    "anime-vanguards", "jujutsu-infinite", "pet-simulator-99", "bee-swarm-simulator",
    "arsenal", "murder-mystery-2", "king-legacy", "blade-ball",
    "the-strongest-battlegrounds", "grow-a-garden", "99-nights-in-the-forest",
    "steal-a-brainrot", "anime-pixel-legends", "anime-adventures", "anime-defenders",
    "da-hood", "brookhaven-rp", "type-soul", "shindo-life", "project-slayers",
    "blue-lock-rivals", "basketball-zero", "dead-rails", "forsaken", "sols-rng",
}

PLATFORM_SALT = {
    "bluesky": 1,
    "pinterest": 3,
    "telegram": 5,
    "discord": 7,
}


def truthy(v):
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def clean_name(name):
    name = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", " ", name or "")
    name = "".join(ch for ch in name if ch.isalnum() or ch in " +-'&:!.")
    return re.sub(r"\s+", " ", name).strip(" -:!.")


def code_url(slug, utm_source, utm_campaign="daily_codes"):
    if not SLUG_RE.match(slug or ""):
        raise ValueError(f"Invalid game slug: {slug!r}")
    slug = canonical_slug(slug)
    src = urllib.parse.quote(str(utm_source).strip(), safe="")
    camp = urllib.parse.quote(str(utm_campaign).strip(), safe="")
    return f"{SITE_BASE}/codes/{slug}?utm_source={src}&utm_medium=social&utm_campaign={camp}"


def games_from_codes(data, min_codes=3):
    games = {}
    for c in data.get("codes", []):
        if str(c.get("status", "")).lower() != "active":
            continue
        slug = (c.get("gameSlug") or "").strip()
        code = (c.get("code") or "").strip()
        if not SLUG_RE.match(slug) or not code or len(code) > 30 or " " in code:
            continue
        g = games.setdefault(slug, {
            "slug": slug,
            "name": clean_name(c.get("gameName") or slug),
            "universeId": c.get("universeId"),
            "codes": [],
        })
        if not g.get("universeId") and c.get("universeId"):
            g["universeId"] = c.get("universeId")
        if code not in g["codes"]:
            g["codes"].append(code)
    return [g for g in games.values() if len(g["codes"]) >= min_codes and g["name"]]


def _extract_js_block(src, marker, open_ch="{", close_ch="}"):
    idx = src.find(marker)
    if idx < 0:
        return ""
    start = src.find(open_ch, idx)
    if start < 0:
        return ""
    depth, in_str, esc = 0, None, False
    n = len(src)
    i = start
    while i < n:
        ch = src[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == in_str:
                in_str = None
        else:
            if ch in STR_QUOTES:
                in_str = ch
            elif ch == "/" and i + 1 < n and src[i + 1] == "/":
                nl = src.find("\n", i)
                if nl < 0:
                    break
                i = nl
            elif ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return src[start:i + 1]
        i += 1
    return ""


def load_worker_games(worker_path=None, min_codes=3):
    """Parse curated popular games with active codes + universeId from worker.js (pure stdlib)."""
    path = worker_path or os.path.join(ROOT, "worker.js")
    try:
        with open(path, encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return []
    block = _extract_js_block(src, "var codesCatalog = {", "{", "}")
    if not block:
        return []
    game_re = re.compile(
        r'(?:universeId\s*:\s*(\d+)\s*,\s*(?:placeId\s*:\s*\d+\s*,\s*)?)?'
        r'slug\s*:\s*"([a-z0-9]+(?:-[a-z0-9]+)*)"\s*,\s*name\s*:\s*"((?:\\.|[^"\\])*)"'
    )
    code_call_re = re.compile(r'\bcode\(\s*"((?:\\.|[^"\\])*)"\s*,\s*"active"')
    code_obj_re = re.compile(r'\{\s*"code"\s*:\s*"((?:\\.|[^"\\])*)"\s*,\s*"status"\s*:\s*"active"')
    matches = list(game_re.finditer(block))
    games = []
    for idx, m in enumerate(matches):
        uid = int(m.group(1)) if m.group(1) else None
        slug = m.group(2)
        name = clean_name(m.group(3).replace('\\"', '"'))
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(block)
        chunk = block[m.end():end]
        codes_pos = chunk.find("codes:")
        if codes_pos < 0:
            continue
        codes_arr = _extract_js_block(chunk[codes_pos:], "[", "[", "]")
        if not codes_arr:
            continue
        codes = []
        for cm in code_call_re.finditer(codes_arr):
            val = cm.group(1).strip()
            if val and len(val) <= 30 and " " not in val and val not in codes:
                codes.append(val)
        for om in code_obj_re.finditer(codes_arr):
            val = om.group(1).strip()
            if val and len(val) <= 30 and " " not in val and val not in codes:
                codes.append(val)
        if len(codes) >= min_codes and name:
            games.append({"slug": slug, "name": name, "universeId": uid, "codes": codes})
    return games


def merge_games(live_games, worker_games, min_codes=3):
    """Merge live codes.json games with worker.js curated catalog (live codes first)."""
    by_slug = {}
    for g in live_games:
        by_slug[g["slug"]] = {
            "slug": g["slug"],
            "name": g["name"],
            "universeId": g.get("universeId"),
            "codes": list(g["codes"]),
        }
    for wg in worker_games:
        existing = by_slug.get(wg["slug"])
        if existing:
            if not existing.get("universeId") and wg.get("universeId"):
                existing["universeId"] = wg["universeId"]
            for c in wg["codes"]:
                if c not in existing["codes"]:
                    existing["codes"].append(c)
        else:
            by_slug[wg["slug"]] = {
                "slug": wg["slug"],
                "name": wg["name"],
                "universeId": wg.get("universeId"),
                "codes": list(wg["codes"]),
            }
    return [g for g in by_slug.values() if len(g["codes"]) >= min_codes and g["name"]]


def load_games(min_codes=3, worker_path=None):
    live_games = []
    try:
        req = urllib.request.Request(CODES_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            live_games = games_from_codes(json.loads(r.read().decode("utf-8")), min_codes=1)
    except Exception as e:
        print(f"[warn] live codes.json failed: {e}; using worker.js curated catalog")
    worker_games = load_worker_games(worker_path=worker_path, min_codes=1)
    return merge_games(live_games, worker_games, min_codes=min_codes)


def resolve_game_image(game, timeout=15):
    """Return a verified HTTPS thumbnail/OG image URL for a game (Roblox API -> page og:image)."""
    if game.get("image_url"):
        return game["image_url"]
    uid = game.get("universeId")
    if uid:
        for url, kind in (
            (f"https://thumbnails.roblox.com/v1/games/multiget/thumbnails?universeIds={uid}&countPerUniverse=1&defaults=true&size=768x432&format=Png&isCircular=false", "multi"),
            (f"https://thumbnails.roblox.com/v1/games/icons?universeIds={uid}&returnPolicy=PlaceHolder&size=512x512&format=Png&isCircular=false", "icon"),
        ):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    payload = json.loads(r.read().decode("utf-8"))
                data = payload.get("data") or []
                if kind == "multi" and data:
                    thumbs = data[0].get("thumbnails") or []
                    img = thumbs[0].get("imageUrl") if thumbs else None
                elif data:
                    img = data[0].get("imageUrl")
                else:
                    img = None
                if img and img.startswith("https://"):
                    return img
            except Exception:
                continue
    slug = game.get("slug")
    if slug and SLUG_RE.match(slug):
        try:
            req = urllib.request.Request(f"{SITE_BASE}/codes/{slug}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                html = r.read(65536).decode("utf-8", errors="ignore")
            m = re.search(r'<meta\s+property=["\']og:image["\']\s+content=["\'](https://[^"\']+)["\']', html, re.I)
            if m:
                return m.group(1)
        except Exception:
            pass
    return None


def load_log(path=LOG_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"posts": []}


def save_log(log, now, path=LOG_PATH):
    cut = (now - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    log["posts"] = [p for p in log.get("posts", []) if p.get("at", "") >= cut]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
        f.write("\n")


def recent_slugs(log, platform, now, days=DEDUP_DAYS):
    cut = now - timedelta(days=days)
    out = set()
    for p in log.get("posts", []):
        if p.get("platform") != platform:
            continue
        try:
            t = datetime.fromisoformat(p["at"].replace("Z", "+00:00"))
        except Exception:
            continue
        if t >= cut:
            out.add(p.get("slug"))
    return out


def record_post(log, platform, slug, post_id, now):
    log.setdefault("posts", []).append({
        "platform": platform,
        "slug": slug,
        "post_id": str(post_id or ""),
        "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    })


def pick_game(games, log, platform, now, seed=None):
    """Pick one popular game not posted to this platform in the last 3 days."""
    if not games:
        return None
    ordered = sorted(games, key=lambda g: (g["slug"] not in POPULAR, -len(g["codes"]), g["slug"]))
    pop = [g for g in ordered if g["slug"] in POPULAR]
    pool = pop if len(pop) >= 3 else (ordered[:60] or ordered)
    salt = PLATFORM_SALT.get(platform, 0)
    rnd_seed = seed if seed is not None else int(now.strftime("%Y%m%d%H"))
    off = (rnd_seed + salt * 5) % max(1, len(pool))
    rotated = pool[off:] + pool[:off]
    recent = recent_slugs(log, platform, now)
    pick = next((g for g in rotated if g["slug"] not in recent), None)
    if pick is None:
        pick = next((g for g in ordered if g["slug"] not in recent), None)
    return pick


def http_post_json(url, payload, headers=None, timeout=30):
    hdrs = {"Content-Type": "application/json", "User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST", headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {"status": r.status}
