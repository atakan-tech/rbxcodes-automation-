#!/usr/bin/env python3
"""Telegram Channel + Discord Webhook auto-poster for rbxcodes.online (pure Python 3 stdlib)."""
import html, json, os, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import common

FENCE = chr(96) * 3


def parse_platform(argv, env):
    raw = None
    for i, tok in enumerate(argv):
        if tok.startswith("--platform="):
            raw = tok.split("=", 1)[1].strip().lower()
        elif tok == "--platform":
            if i + 1 >= len(argv):
                raise ValueError("--platform requires a value (all|telegram|discord)")
            raw = argv[i + 1].strip().lower()
    if raw is None:
        raw = (env.get("ALERT_PLATFORM") or "all").strip().lower()
    if raw not in ("all", "telegram", "discord"):
        raise ValueError(f"Invalid platform: {raw!r} (expected all, telegram, or discord)")
    return raw


ALERT_TEMPLATES = (
    "Cross-checked daily across public sources. Codes may expire quickly.",
    "New drop spotted — copy fast before it expires.",
    "Cross-checked today across official & community sources.",
)


def pick_alert_note(game, now, new_only=False):
    if new_only:
        return ALERT_TEMPLATES[1]
    idx = (now.toordinal() + len(game.get("slug") or "")) % len(ALERT_TEMPLATES)
    return ALERT_TEMPLATES[idx]


def build_telegram_payload(game, chat_id, now, new_only=False):
    codes = game["codes"][:5] if new_only else game["codes"][:4]
    url = common.code_url(
        game["slug"],
        utm_source="telegram",
        utm_campaign="new_code_alerts" if new_only else "code_alerts",
    )
    title = html.escape(
        (f"🆕 {game['name']} — New Code" + ("s" if len(codes) > 1 else ""))
        if new_only
        else f"{game['name']} Codes ({now.strftime('%B')} {now.year})"
    )
    code_lines = [
        f"• <b><code>{html.escape(c)}</code></b>" if new_only else f"• <code>{html.escape(c)}</code>"
        for c in codes
    ]
    note = html.escape(pick_alert_note(game, now, new_only=new_only))
    cta = "View all active codes on rbxcodes.online →" if new_only else "Full code list &amp; how to redeem →"
    text = "\n".join([
        f"<b>{title}</b>",
        "",
        *code_lines,
        "",
        note,
        f'<a href="{html.escape(url, quote=True)}">{cta}</a>',
    ])
    assert "\u2028" not in text and "\u2029" not in text
    return {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }


BRAND_ICON_URL = "https://rbxcodes.online/icons/icon-512.png"


def build_discord_payload(game, now, image_url=None, new_only=False):
    url = common.code_url(game["slug"], utm_source="discord", utm_campaign="new_code_alerts" if new_only else "daily_codes")
    rewards = game.get("rewards") or {}
    lines = []
    for code in game["codes"][:5]:
        rw = str(rewards.get(code) or "").strip()
        lines.append(f"• **`{code}`**" + (f" — {rw}" if rw else ""))
    lines.append("")
    lines.append(pick_alert_note(game, now, new_only=new_only))
    lines.append(f"[View all active codes on rbxcodes.online →]({url})")
    desc = "\n".join(lines)
    assert "\u2028" not in desc and "\u2029" not in desc
    embed = {
        "color": 0x22C55E,
        "author": {"name": "RBXCodes • Live Update", "url": "https://rbxcodes.online", "icon_url": BRAND_ICON_URL},
        "title": (f"🆕 {game['name']} — New Code" + ("s" if len(game["codes"][:5]) > 1 else "")) if new_only else f"🎁 {game['name']} — Active Codes",
        "url": url,
        "description": desc,
        "footer": {"text": "rbxcodes.online • Cross-checked daily", "icon_url": BRAND_ICON_URL},
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if image_url:
        embed["thumbnail"] = {"url": image_url}
    return {
        "username": "RBXCodes",
        "avatar_url": BRAND_ICON_URL,
        "embeds": [embed],
    }


def send_telegram(bot_token, payload):
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    res = common.http_post_json(url, payload)
    msg = res.get("result") or {}
    return msg.get("message_id") or ""


def send_discord(webhook_url, payload):
    res = common.http_post_json(webhook_url, payload)
    return res.get("id") or "ok"


SEEN_PATH = os.path.join(common.ROOT, "data", "social-seen-codes.json")
MAX_GAMES_PER_RUN = 5


def norm(code):
    return str(code or "").strip().lower()


def load_live_games():
    local_path = os.path.join(common.ROOT, "data", "codes.json")
    if os.path.exists(local_path):
        with open(local_path, encoding="utf-8") as f:
            return common.games_from_codes(json.load(f), min_codes=1)
    import urllib.request
    req = urllib.request.Request(common.CODES_URL, headers={"User-Agent": common.UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return common.games_from_codes(json.loads(r.read().decode("utf-8")), min_codes=1)


def load_seen(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("seen_codes", {}) if isinstance(data, dict) else {}


def save_seen(seen, now, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    out = {"updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "seen_codes": {k: sorted(set(v)) for k, v in sorted(seen.items())}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
        f.write("\n")


def seed_all(games, seen):
    for g in games:
        seen.setdefault(g["slug"], [])
        for c in g["codes"]:
            if norm(c) not in seen[g["slug"]]:
                seen[g["slug"]].append(norm(c))
    return seen


def find_new(games, seen):
    out = []
    for g in games:
        known = set(seen.get(g["slug"], []))
        new, dup = [], set()
        for c in g["codes"]:
            n = norm(c)
            if n and n not in known and n not in dup:
                dup.add(n)
                new.append(c)
        if new:
            out.append(dict(g, codes=new))
    return out


def main(argv=None, env=None, now=None, games=None, log_path=common.LOG_PATH, image_resolver=None, seen_path=None, sender=None):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    seen_path = seen_path or SEEN_PATH
    dry = "--dry-run" in argv or common.truthy(env.get("SOCIAL_DRY_RUN"))
    try:
        target = parse_platform(argv, env)
    except ValueError as e:
        print(f"[error] {e}")
        return 1
    now = now or datetime.now(timezone.utc)
    if games is None:
        try:
            games = load_live_games()
        except Exception as e:
            print(f"[alerts] live codes.json failed ({e}); skipping run safely.")
            return 0
    games = [g for g in games if g.get("codes")]
    seen = load_seen(seen_path)

    if seen is None or "--seed" in argv:
        seen = seed_all(games, seen or {})
        n = sum(len(v) for v in seen.values())
        if dry:
            print(f"[alerts][dry-run] Would seed {len(seen)} games / {n} codes. Nothing posted.")
        else:
            save_seen(seen, now, seen_path)
            print(f"[alerts] Seeded {len(seen)} games / {n} codes into {seen_path}. Nothing posted.")
        return 0

    new_games = find_new(games, seen)
    if not new_games:
        print("[alerts] No new codes since last check.")
        return 0
    print(f"[alerts] {len(new_games)} game(s) with new codes; posting up to {MAX_GAMES_PER_RUN}.")
    new_games = new_games[:MAX_GAMES_PER_RUN]

    tg_token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    tg_chat = (env.get("TELEGRAM_CHAT_ID") or "").strip()
    dc_url = (env.get("DISCORD_WEBHOOK_URL") or "").strip()
    want_tg = target in ("all", "telegram")
    want_dc = target in ("all", "discord")
    tg_ready = want_tg and bool(tg_token and tg_chat)
    dc_ready = want_dc and bool(dc_url)
    if not dry:
        if want_tg and not tg_ready:
            print("Telegram not configured (missing TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID). Skipping cleanly.")
        if want_dc and not dc_ready:
            print("Discord not configured (missing DISCORD_WEBHOOK_URL). Skipping cleanly.")
        if not tg_ready and not dc_ready:
            return 0

    resolver = image_resolver or common.resolve_game_image
    send_tg = (sender or {}).get("telegram", send_telegram)
    send_dc = (sender or {}).get("discord", send_discord)
    changed, failures = False, 0
    for game in new_games:
        ok = False
        if want_tg and (dry or tg_ready):
            payload = build_telegram_payload(game, tg_chat or "<TELEGRAM_CHAT_ID>", now, new_only=True)
            print(f"===== Telegram -> {game['slug']} (new: {', '.join(game['codes'])}) =====")
            if dry:
                print(json.dumps(payload, indent=2, ensure_ascii=False))
                print("[telegram][dry-run] Nothing posted.")
            else:
                try:
                    print(f"[telegram] Sent message {send_tg(tg_token, payload)}")
                    ok = True
                except Exception as e:
                    failures += 1
                    detail = e.read().decode(errors="replace")[:300] if hasattr(e, "read") else ""
                    print(f"[telegram] Post failed: {e} {detail}")
        if want_dc and (dry or dc_ready):
            try:
                img = resolver(game)
            except Exception:
                img = None
            payload = build_discord_payload(game, now, image_url=img, new_only=True)
            print(f"===== Discord -> {game['slug']} (new: {', '.join(game['codes'])}) =====")
            if dry:
                print(json.dumps(payload, indent=2, ensure_ascii=False))
                print("[discord][dry-run] Nothing posted.")
            else:
                try:
                    print(f"[discord] Posted embed ({send_dc(dc_url, payload)})")
                    ok = True
                except Exception as e:
                    failures += 1
                    detail = e.read().decode(errors="replace")[:300] if hasattr(e, "read") else ""
                    print(f"[discord] Post failed: {e} {detail}")
        if ok:
            seen.setdefault(game["slug"], [])
            seen[game["slug"]].extend(norm(c) for c in game["codes"])
            changed = True
    if changed:
        save_seen(seen, now, seen_path)
    return 1 if failures and not changed else 0


if __name__ == "__main__":
    sys.exit(main())
