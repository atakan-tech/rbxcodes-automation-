#!/usr/bin/env python3
"""Multi-account X auto-poster for rbxcodes.online (X API v2 Free Tier, OAuth 1.0a, stdlib only)."""
import base64, hashlib, hmac, json, os, re, secrets, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOG_PATH = os.path.join(HERE, "x_posts_log.json")
CODES_URL = "https://raw.githubusercontent.com/ymptbpws5d-glitch/rbxcodes-automation-/main/data/codes.json"
TWEET_URL = "https://api.x.com/2/tweets"
MAX_SLOTS = 5
DEDUP_DAYS = 3
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
POPULAR = {
    "blox-fruits", "rivals", "dress-to-impress", "fisch", "adopt-me",
    "anime-vanguards", "jujutsu-infinite", "pet-simulator-99", "bee-swarm-simulator",
    "arsenal", "murder-mystery-2", "king-legacy", "blade-ball",
    "the-strongest-battlegrounds", "grow-a-garden", "99-nights-in-the-forest",
    "steal-a-brainrot", "anime-pixel-legends", "anime-adventures", "anime-defenders",
    "da-hood", "brookhaven-rp", "type-soul", "shindo-life", "project-slayers",
    "blue-lock-rivals", "basketball-zero", "dead-rails", "forsaken", "sols-rng",
}
FIELDS = ["API_KEY", "API_SECRET", "ACCESS_TOKEN", "ACCESS_SECRET"]
STR_QUOTES = ('"', "'", chr(96))

# ---------- OAuth 1.0a (RFC 5849) ----------
def pct(s):
    return urllib.parse.quote(str(s), safe="~-._")

def oauth_header(method, url, ck, cs, tk, ts, nonce=None, timestamp=None, extra_params=None):
    p = {
        "oauth_consumer_key": ck,
        "oauth_nonce": nonce or secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(timestamp or int(time.time())),
        "oauth_token": tk,
        "oauth_version": "1.0",
    }
    allp = dict(p)
    allp.update(extra_params or {})
    norm = "&".join(f"{k}={v}" for k, v in sorted((pct(k), pct(v)) for k, v in allp.items()))
    base = "&".join([method.upper(), pct(url), pct(norm)])
    key = f"{pct(cs)}&{pct(ts)}".encode()
    p["oauth_signature"] = base64.b64encode(hmac.new(key, base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{pct(k)}="{pct(v)}"' for k, v in sorted(p.items()))

# ---------- accounts ----------
def discover_accounts(env=None):
    env = os.environ if env is None else env
    accs = []
    for n in range(1, MAX_SLOTS + 1):
        vals = {f: (env.get(f"X_ACC{n}_{f}") or "").strip() for f in FIELDS}
        if all(vals.values()):
            accs.append({"slot": n, "name": (env.get(f"X_ACC{n}_NAME") or "").strip() or f"account_{n}", **vals})
    return accs

def parse_account_slot(argv, env):
    """Return int 1..MAX_SLOTS, or None for 'all'. Raises ValueError on invalid input."""
    raw = None
    for i, tok in enumerate(argv):
        if tok.startswith("--account-slot="):
            raw = tok.split("=", 1)[1].strip()
        elif tok == "--account-slot":
            if i + 1 >= len(argv):
                raise ValueError("--account-slot requires a value (1..5 or all)")
            raw = argv[i + 1].strip()
    if raw is None:
        raw = (env.get("X_ACCOUNT_SLOT") or "").strip()
    if not raw or raw.lower() == "all":
        return None
    try:
        slot = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid account slot: {raw!r} (expected 1..{MAX_SLOTS} or all)") from exc
    if not (1 <= slot <= MAX_SLOTS):
        raise ValueError(f"Account slot out of range: {slot} (expected 1..{MAX_SLOTS})")
    return slot

def required_secrets_msg():
    lines = ["No X accounts configured. Add these GitHub Secrets (repo -> Settings -> Secrets and variables -> Actions):"]
    for n in (1, 2):
        lines.append("  " + ", ".join(f"X_ACC{n}_{f}" for f in FIELDS) + f"  (optional X_ACC{n}_NAME)")
    lines.append("  ... up to X_ACC5_*. Exiting cleanly.")
    return "\n".join(lines)

# ---------- codes ----------
def clean_name(name):
    name = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", " ", name or "")
    name = "".join(ch for ch in name if ch.isalnum() or ch in " +-'&:!.")
    return re.sub(r"\s+", " ", name).strip(" -:!.")

def games_from_codes(data, min_codes=3):
    games = {}
    for c in data.get("codes", []):
        if str(c.get("status", "")).lower() != "active":
            continue
        slug, code = c.get("gameSlug") or "", (c.get("code") or "").strip()
        if not SLUG_RE.match(slug) or not code or len(code) > 30 or " " in code:
            continue
        g = games.setdefault(slug, {"slug": slug, "name": clean_name(c.get("gameName") or slug), "codes": []})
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
    """Parse curated popular games with active codes directly from worker.js (pure stdlib)."""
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
        r'slug\s*:\s*"([a-z0-9]+(?:-[a-z0-9]+)*)"\s*,\s*name\s*:\s*"((?:\\.|[^"\\])*)"'
    )
    code_call_re = re.compile(r'\bcode\(\s*"((?:\\.|[^"\\])*)"\s*,\s*"active"')
    code_obj_re = re.compile(r'\{\s*"code"\s*:\s*"((?:\\.|[^"\\])*)"\s*,\s*"status"\s*:\s*"active"')
    matches = list(game_re.finditer(block))
    games = []
    for idx, m in enumerate(matches):
        slug = m.group(1)
        name = clean_name(m.group(2).replace('\\"', '"'))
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
            games.append({"slug": slug, "name": name, "codes": codes})
    return games

def load_worker_fallback():
    """Backwards-compatible dict wrapper returning worker.js active codes."""
    codes = []
    for g in load_worker_games(min_codes=1):
        for c in g["codes"]:
            codes.append({"gameSlug": g["slug"], "gameName": g["name"], "code": c, "status": "active"})
    return {"codes": codes}

def merge_games(live_games, worker_games, min_codes=3):
    """Merge live codes.json games with worker.js curated catalog (live codes first)."""
    by_slug = {}
    for g in live_games:
        by_slug[g["slug"]] = {"slug": g["slug"], "name": g["name"], "codes": list(g["codes"])}
    for wg in worker_games:
        existing = by_slug.get(wg["slug"])
        if existing:
            for c in wg["codes"]:
                if c not in existing["codes"]:
                    existing["codes"].append(c)
        else:
            by_slug[wg["slug"]] = {"slug": wg["slug"], "name": wg["name"], "codes": list(wg["codes"])}
    return [g for g in by_slug.values() if len(g["codes"]) >= min_codes and g["name"]]

def load_games(min_codes=3, worker_path=None):
    live_games = []
    try:
        with urllib.request.urlopen(CODES_URL, timeout=30) as r:
            live_games = games_from_codes(json.loads(r.read().decode("utf-8")), min_codes=1)
    except Exception as e:
        print(f"[warn] live codes.json failed: {e}; using worker.js curated catalog")
    worker_games = load_worker_games(worker_path=worker_path, min_codes=1)
    return merge_games(live_games, worker_games, min_codes=min_codes)

# ---------- log / selection ----------
def load_log(path=LOG_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"posts": []}

def recent_slugs(log, account, now, days=DEDUP_DAYS):
    cut = now - timedelta(days=days)
    out = set()
    for p in log.get("posts", []):
        try:
            t = datetime.fromisoformat(p["at"].replace("Z", "+00:00"))
        except Exception:
            continue
        if p.get("account") == account and t >= cut:
            out.add(p.get("slug"))
    return out

def today_slugs_any_account(log, now):
    day_prefix = now.strftime("%Y-%m-%d")
    return {p.get("slug") for p in log.get("posts", []) if str(p.get("at", "")).startswith(day_prefix)}

def assign_games(accounts, games, log, now, seed=None):
    """Each account gets a distinct popular game, not posted by that account in the last 3 days."""
    rnd_seed = seed if seed is not None else int(now.strftime("%Y%m%d%H"))
    ordered = sorted(games, key=lambda g: (g["slug"] not in POPULAR, -len(g["codes"]), g["slug"]))
    pop = [g for g in ordered if g["slug"] in POPULAR]
    pool = pop if len(pop) >= max(3, len(accounts)) else (ordered[:60] or ordered)
    used_today = today_slugs_any_account(log, now)
    used, out = set(), {}
    for a in accounts:
        recent = recent_slugs(log, a["name"], now)
        off = (rnd_seed + (a["slot"] - 1) * 7) % max(1, len(pool))
        rotated = pool[off:] + pool[:off]
        pick = next((g for g in rotated if g["slug"] not in used and g["slug"] not in recent and g["slug"] not in used_today), None)
        if pick is None:
            pick = next((g for g in rotated if g["slug"] not in used and g["slug"] not in recent), None)
        if pick is None:
            pick = next((g for g in ordered if g["slug"] not in used and g["slug"] not in recent), None)
        if pick:
            used.add(pick["slug"])
            out[a["name"]] = pick
    return out

# ---------- text ----------
OUTROS = [
    ["all working rn — full list:", "tested today — more codes:"],
    ["free stuff, grab it quick:", "worked for me today — all codes:"],
    ["new ones dropped — full list:", "go claim em — rest here:"],
    ["still active today — all codes:", "redeem fast — full list:"],
    ["fresh codes, enjoy — all codes:", "checked today — more here:"],
]
REPLIES = [
    "Full list + how to redeem: {url}",
    "More codes for this game here: {url}",
    "All active codes (updated daily): {url}",
    "Rest of the codes + rewards: {url}",
    "Full updated list: {url}",
]

def code_url(slug):
    if not SLUG_RE.match(slug):
        raise ValueError("bad slug")
    return f"https://rbxcodes.online/codes/{slug}?utm_source=x&utm_medium=social&utm_campaign=daily_codes"

def build_tweets(game, variant, now, link_in_reply=False):
    head = f"{game['name']} codes ({now.strftime('%B')} {now.year})"
    outro = OUTROS[variant % len(OUTROS)][(now.day + variant) % 2]
    url = code_url(game["slug"])
    for k in (4, 3):
        codes = game["codes"][:k]
        main = "\n".join([head] + codes + ["", outro])
        if not link_in_reply:
            main = main + "\n" + url
        if len(main) < 280:
            break
    else:
        main = "\n".join([head] + game["codes"][:3])[:279]
    reply = REPLIES[variant % len(REPLIES)].format(url=url) if link_in_reply else None
    assert "\u2028" not in main and "\u2029" not in main
    assert len(main) < 280 and (reply is None or len(reply) < 280)
    return main, reply

# ---------- X API ----------
def post_tweet(acc, text, reply_to=None):
    body = {"text": text}
    if reply_to:
        body["reply"] = {"in_reply_to_tweet_id": reply_to}
    req = urllib.request.Request(TWEET_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": oauth_header("POST", TWEET_URL, acc["API_KEY"], acc["API_SECRET"], acc["ACCESS_TOKEN"], acc["ACCESS_SECRET"]),
        "Content-Type": "application/json", "User-Agent": "rbxcodes-x-pipeline/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())["data"]["id"]

def truthy(v):
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")

def main(argv=None, env=None, now=None, games=None, log_path=LOG_PATH):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    dry = "--dry-run" in argv or truthy(env.get("X_DRY_RUN"))
    link_in_reply = str(env.get("X_LINK_IN_REPLY", "true")).strip().lower() not in ("0", "false", "no", "off")
    try:
        slot = parse_account_slot(argv, env)
    except ValueError as e:
        print(f"[error] {e}")
        return 1
    accounts = discover_accounts(env)
    if slot is not None:
        accounts = [a for a in accounts if a["slot"] == slot]
        if not accounts:
            if dry:
                print(f"[dry-run] Slot {slot} is not configured yet (missing X_ACC{slot}_* secrets); previewing with placeholder account.")
                accounts = [{"slot": slot, "name": f"account_{slot}"}]
            else:
                print(f"X account slot {slot} is not configured (missing X_ACC{slot}_* secrets). Exiting cleanly.")
                return 0
    elif not accounts:
        print(required_secrets_msg())
        return 0
    now = now or datetime.now(timezone.utc)
    games = games if games is not None else load_games()
    if not games:
        print("No games with >=3 active codes found; nothing to post.")
        return 0
    log = load_log(log_path)
    plan = assign_games(accounts, games, log, now)
    changed, failures = False, 0
    for a in accounts:
        g = plan.get(a["name"])
        if not g:
            print(f"[{a['name']}] no eligible game (3-day dedup)")
            continue
        variant = (a["slot"] - 1 + now.timetuple().tm_yday) % len(OUTROS)
        text, reply = build_tweets(g, variant, now, link_in_reply)
        print(f"===== {a['name']} (slot {a['slot']}) -> {g['slug']} =====\n{text}\n({len(text)} chars)")
        if reply:
            print(f"--- reply ---\n{reply}\n({len(reply)} chars)")
        if dry:
            continue
        try:
            tid = post_tweet(a, text)
            rid = post_tweet(a, reply, reply_to=tid) if reply else None
            print(f"[{a['name']}] posted {tid}" + (f" reply {rid}" if rid else ""))
            log.setdefault("posts", []).append({
                "account": a["name"], "slot": a["slot"], "slug": g["slug"],
                "tweet_id": tid, "reply_id": rid, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            changed = True
        except Exception as e:
            failures += 1
            detail = e.read().decode(errors="replace")[:300] if hasattr(e, "read") else ""
            print(f"[{a['name']}] post failed: {e} {detail}")
    if changed:
        cut = now - timedelta(days=30)
        log["posts"] = [p for p in log["posts"] if p.get("at", "") >= cut.strftime("%Y-%m-%dT%H:%M:%SZ")]
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(log, f, indent=2)
            f.write("\n")
    if dry:
        print("[dry-run] nothing posted.")
    return 1 if failures and not changed else 0

if __name__ == "__main__":
    sys.exit(main())
