"""Daily X reply-suggestion email generator (NEVER posts replies automatically).

Finds recent relevant Roblox posts on X:
  - If X_BEARER_TOKEN is set: uses X API v2 recent search for players asking for
    codes ("Blox Fruits code", "RIVALS code", "Fisch code", "Grow a Garden code")
    AND timelines of big Roblox accounts / game devs.
  - Free fallback (no API key): politely reads public X syndication timelines for
    curated big Roblox accounts & devs, sequentially with delay and 429 handling.

For each post:
  - If someone is asking for a code for a game we track, prewrites a helpful reply
    with actual working code(s) from our data (NO link, NO self-promo).
  - Otherwise picks a contextually fitting reply from Selina's 10 reply templates.
  - Generates a one-tap link: https://x.com/intent/post?in_reply_to=<id>&text=<urlencoded>

Sends a clean HTML email via Cloudflare Worker mailer (MAILER_URL / MAILER_SECRET).
PUBLIC REPO SAFETY: Never logs email addresses, recipients, or tokens.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from games import load_games, utc_now
from runtime import add_common_args, env_token
from site_slugs import canonical_slug, fix_url
from x_reply_lang import detect_lang, suggest_reply_lang

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# Curated big Roblox accounts & game dev studios
CURATED_HANDLES: tuple[str, ...] = (
    "Roblox",
    "Bloxy_News",
    "BloxFruits",
    "PlayAdoptMe",
    "NosniyGames",
    "FischRoblox",
    "BladeBallRoblox",
    "BedWarsRoblox",
)

# X API v2 search queries (used when X_BEARER_TOKEN is configured)
CODE_REQUEST_QUERIES: tuple[str, ...] = (
    '("Blox Fruits code" OR "Blox Fruits codes") -is:retweet -is:reply lang:en',
    '("RIVALS code" OR "Roblox RIVALS codes") -is:retweet -is:reply lang:en',
    '("Fisch code" OR "Roblox Fisch codes") -is:retweet -is:reply lang:en',
    '("Grow a Garden code" OR "Grow a Garden codes") -is:retweet -is:reply lang:en',
)

# Selina's 10 reply templates (helpful, no links, no self-promotion)
REPLY_TEMPLATES: tuple[str, ...] = (
    "Love this update! The new map looks insane 🔥 Has anyone found the secret area yet?",
    "Quick tip for new players: save your first rewards for upgrades, it pays off way more later 👍",
    "This game is so underrated. The community here is awesome!",
    "Congrats to the devs! You can tell a lot of work went into this ❤️",
    "Does this work on mobile too? Asking for a friend who plays on tablet 😄",
    "Pro tip: check the in-game settings menu. There's a redeem button for codes at the top.",
    "That trailer is clean 🎬 Which feature are you most excited about?",
    "I've been playing since the early days and this is my favorite update so far!",
    "Anyone else grinding this event? What's your best strategy for the final stage?",
    "Fun fact: you can usually redeem codes in the game's menu once per account. Always worth checking for new ones 🎁",
)

# Selina's 8 fallback reply texts (used only when X returns 0 posts); placeholders {game} {link}
FALLBACK_REPLY_TEMPLATES: tuple[str, ...] = (
    "Hey! Here's a page that keeps the latest {game} codes up to date: {link}. Hope you find a good one! 🎮",
    'Looking for {game} codes? This list is updated regularly, so expired ones get cleaned out: {link}',
    "Good timing! I've seen a few working {game} codes lately. You can find them all here: {link}",
    "Codes for {game} change fast, so it helps to check a current list. This one's a good start: {link}",
    "Happy to help! You'll find active {game} codes and how to redeem them here: {link}",
    "If you're hunting for {game} codes, try this: {link}. Worth checking back often, since new ones drop now and then.",
    'Fellow player here! This page tracks {game} codes and marks which ones still work: {link} Enjoy the free rewards!',
    "Quick tip for {game}: codes expire quickly, so grab them while they're live. Here's the current list: {link}",
)

CODE_ASK_RE = re.compile(
    r"(?i)\b(any\s+(?:[\w']+\s+){0,4}codes?|need\s+a?\s*code|got\s+any\s+codes?|working\s+codes?|new\s+codes?\?|looking\s+for\s+.*codes?|anyone\s+have\s+.*codes?|drop\s+.*codes?)\b"
)


def build_intent_url(tweet_id: str, reply_text: str) -> str:
    params = urllib.parse.urlencode(
        {"in_reply_to": str(tweet_id).strip(), "text": reply_text.strip()},
        quote_via=urllib.parse.quote,
    )
    return f"https://x.com/intent/post?{params}"


def match_game_in_text(text: str, games: list[dict]) -> dict | None:
    lower = text.lower()
    # Prefer longer, more specific game names first to avoid false matches on short names
    ranked = sorted(games, key=lambda g: len(str(g.get("name") or "")), reverse=True)
    for game in ranked:
        name = str(game.get("name") or "").strip().lower()
        if len(name) < 4:
            continue
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", lower):
            return game
    return None


def suggest_reply(tweet: dict, games: list[dict], index: int = 0) -> tuple[str, str]:
    """Return (reply_text, reason_label). Never includes links or self-promo."""
    # Non-English posts get a reply in the post's own language (free, no API)
    if detect_lang(tweet) != "en":
        return suggest_reply_lang(tweet, games, index)
    text = str(tweet.get("text") or "")
    lower = text.lower()

    # 1) If the author is asking for a code and we have active codes for that game -> give real code directly!
    matched_game = match_game_in_text(text, games)
    is_code_ask = bool(CODE_ASK_RE.search(text)) or (
        tweet.get("source") == "x_search_code_ask" and "code" in lower
    )
    if matched_game and is_code_ask:
        active = [c for c in (matched_game.get("codes") or []) if c.get("code")]
        if active:
            top = active[:2]
            parts = []
            for item in top:
                c = str(item["code"]).strip()
                rew = str(item.get("reward") or "").strip()
                parts.append(f"{c} ({rew})" if rew else c)
            codes_str = " and ".join(parts)
            reply = f"Try {codes_str} — working in {matched_game['name']} right now! Redeem in the in-game codes menu 🎁"
            if len(reply) > 260:
                reply = f"Try {top[0]['code']} — working in {matched_game['name']} right now! 🎁"
            return reply, f"Direkter Code ({matched_game['name']})"

    # 2) Otherwise choose the best-fitting template from Selina's 10 reply templates
    if "trailer" in lower or "teaser" in lower or "video" in lower:
        return REPLY_TEMPLATES[6], "Vorlage #7 (Trailer)"
    if "event" in lower or "grind" in lower or "boss" in lower or "stage" in lower:
        return REPLY_TEMPLATES[8], "Vorlage #9 (Event)"
    if "map" in lower or "area" in lower or "world" in lower:
        return REPLY_TEMPLATES[0], "Vorlage #1 (Update/Map)"
    if "update" in lower or "patch" in lower or "rework" in lower:
        return REPLY_TEMPLATES[7], "Vorlage #8 (Update)"
    if "mobile" in lower or "tablet" in lower or "ios" in lower or "android" in lower:
        return REPLY_TEMPLATES[4], "Vorlage #5 (Mobile)"
    if "code" in lower or "redeem" in lower or "reward" in lower:
        pick = REPLY_TEMPLATES[5] if index % 2 == 0 else REPLY_TEMPLATES[9]
        lbl = "Vorlage #6 (Code-Tipp)" if index % 2 == 0 else "Vorlage #10 (Code-Tipp)"
        return pick, lbl

    # Rotate general community templates (#2, #3, #4)
    general_indices = (1, 2, 3)
    tpl_idx = general_indices[index % len(general_indices)]
    return REPLY_TEMPLATES[tpl_idx], f"Vorlage #{tpl_idx + 1} (Community)"


def fetch_syndication_timeline(handle: str, *, opener=None, timeout: int = 12) -> list[dict]:
    """Fetch recent public tweets from X's syndication endpoint (free, no auth)."""
    opener = opener or urllib.request.urlopen
    url = f"https://syndication.twitter.com/srv/timeline-profile/screen-name/{urllib.parse.quote(handle)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with opener(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        body,
        re.S,
    )
    if not match:
        return []
    payload = json.loads(match.group(1))
    entries = (((payload.get("props") or {}).get("pageProps") or {}).get("timeline") or {}).get("entries") or []
    tweets: list[dict] = []
    for entry in entries:
        t = (entry.get("content") or {}).get("tweet") or {}
        tid = str(t.get("id_str") or t.get("id") or "").strip()
        text = str(t.get("full_text") or t.get("text") or "").strip()
        if not tid or not text or text.startswith("RT @"):
            continue
        author = str((t.get("user") or {}).get("screen_name") or handle).strip()
        tweets.append(
            {
                "id": tid,
                "author": author,
                "text": text,
                "createdAt": str(t.get("created_at") or ""),
                "url": f"https://x.com/{author}/status/{tid}",
                "source": "syndication",
                "lang": str(t.get("lang") or ""),
            }
        )
    return tweets


def fetch_x_api_recent_search(query: str, bearer_token: str, *, opener=None, max_results: int = 10) -> list[dict]:
    """Search recent X posts via official X API v2 (requires X_BEARER_TOKEN)."""
    opener = opener or urllib.request.urlopen
    qs = urllib.parse.urlencode(
        {
            "query": query,
            "max_results": max(10, min(max_results, 25)),
            "tweet.fields": "created_at,author_id,public_metrics",
            "expansions": "author_id",
            "user.fields": "username",
        }
    )
    url = f"https://api.twitter.com/2/tweets/search/recent?{qs}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {bearer_token}",
            "Accept": "application/json",
            "User-Agent": "rbxcodes-reply-helper/1.0",
        },
    )
    with opener(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    users = {
        str(u.get("id")): str(u.get("username") or "user")
        for u in ((data.get("includes") or {}).get("users") or [])
    }
    tweets: list[dict] = []
    for item in data.get("data") or []:
        tid = str(item.get("id") or "").strip()
        text = str(item.get("text") or "").strip()
        if not tid or not text:
            continue
        author = users.get(str(item.get("author_id") or ""), "user")
        tweets.append(
            {
                "id": tid,
                "author": author,
                "text": text,
                "createdAt": str(item.get("created_at") or ""),
                "url": f"https://x.com/{author}/status/{tid}",
                "source": "x_search_code_ask",
            }
        )
    return tweets


def collect_candidate_tweets(
    *,
    bearer_token: str = "",
    handles: tuple[str, ...] = CURATED_HANDLES,
    opener=None,
    sleeper=None,
    max_items: int = 12,
) -> tuple[list[dict], list[str]]:
    """Collect recent Roblox tweets from X API v2 (if token) and/or free syndication."""
    sleeper = sleeper or time.sleep
    collected: list[dict] = []
    notes: list[str] = []
    seen_ids: set[str] = set()

    if bearer_token:
        for query in CODE_REQUEST_QUERIES:
            try:
                found = fetch_x_api_recent_search(query, bearer_token, opener=opener, max_results=10)
                for t in found[:3]:
                    if t["id"] not in seen_ids:
                        seen_ids.add(t["id"])
                        collected.append(t)
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                notes.append(f"X API Suche eingeschränkt ({type(exc).__name__})")
                break
    else:
        notes.append("Kein X_BEARER_TOKEN gesetzt — Live-Suche nach Code-Fragen ist optional nachrüstbar.")

    # Sequential polite syndication reads for big Roblox accounts & devs
    for idx, handle in enumerate(handles):
        if len(collected) >= max_items:
            break
        if idx > 0:
            sleeper(2.5)
        try:
            items = fetch_syndication_timeline(handle, opener=opener)
            for t in items[:2]:
                if t["id"] not in seen_ids:
                    seen_ids.add(t["id"])
                    collected.append(t)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                notes.append("X Syndication Rate-Limit (HTTP 429) erreicht — frühzeitig gestoppt.")
                break
            notes.append(f"@{handle}: HTTP {exc.code}")
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            notes.append(f"@{handle}: Abruf fehlgeschlagen")

    return collected[:max_items], notes




def _freshest_active_codes(game: dict) -> list[dict]:
    """Return active codes newest-first; malformed timestamps sort last."""
    active = []
    for item in game.get("codes") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("status") or "active").lower() != "active":
            continue
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        stamp = str(item.get("addedAt") or item.get("firstSeenAt") or item.get("lastCheckedAt") or "")
        parsed = None
        if stamp:
            try:
                parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                parsed = parsed.astimezone(timezone.utc)
            except ValueError:
                parsed = None
        active.append((parsed or datetime.min.replace(tzinfo=timezone.utc), {
            "code": code,
            "reward": str(item.get("reward") or "").strip(),
            "addedAt": stamp,
        }))
    active.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in active]


def _clean_game_name(name: str) -> str:
    """Drop [TAG] prefixes and emoji so replies and X searches use the plain game name."""
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", str(name or ""))
    cleaned = "".join(ch for ch in cleaned if ch.isalnum() or ch in " '&:+!-.")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:")
    return cleaned or str(name or "").strip()


def build_fallback_suggestions(games: list[dict], *, limit: int = 8, rotation: int = 0) -> tuple[list[dict], list[dict]]:
    """Build 5–8 copy-ready replies from tracked games when X returns no posts."""
    ranked = []
    for game in games:
        active = _freshest_active_codes(game)
        if not active:
            continue
        ranked.append((active[0].get("addedAt") or "", game, active))
    ranked.sort(key=lambda row: row[0], reverse=True)
    top_games = ranked[:5]
    if not top_games:
        return [], []

    suggestions = []
    count = max(5, min(int(limit), 8))
    for idx in range(count):
        _, game, active = top_games[idx % len(top_games)]
        code = active[0]
        name = _clean_game_name(game["name"])
        template_index = (rotation + idx) % len(FALLBACK_REPLY_TEMPLATES)
        link = "https://rbxcodes.online/codes/" + canonical_slug(game['slug'], game.get("name"))
        reply = FALLBACK_REPLY_TEMPLATES[template_index].format(game=name, link=link)
        reward = f" ({code['reward']})" if code.get("reward") else ""
        reply = f"{reply}\n\nLatest active {name} code: {code['code']}{reward}"
        suggestions.append({
            "author": "RBX Codes",
            "text": f"Copy-ready reply for {game['name']}",
            "url": link,
            "reply": reply,
            "reason": f"Fallback · {game['name']} · {code['code']}",
            "intentUrl": "",
            "fallback": True,
        })

    searches = [
        {"label": 'roblox codes', "url": "https://x.com/search?q=roblox%20codes&f=live"},
        {"label": 'roblox code', "url": "https://x.com/search?q=roblox%20code&f=live"},
    ]
    for _, game, _ in top_games:
        name = _clean_game_name(game["name"])
        query = urllib.parse.quote(f"{name} codes")
        searches.append({
            "label": f"{name} codes",
            "url": f"https://x.com/search?q={query}&f=live",
        })
    return suggestions, searches


def render_html_email(
    suggestions: list[dict],
    notes: list[str],
    now: datetime | None = None,
    searches: list[dict] | None = None,
) -> tuple[str, str]:
    now = now or utc_now()
    date_label = now.strftime("%d.%m.%Y")
    subject = f"RBX Codes – X Antwort-Liste ({date_label}) · {len(suggestions)} Vorschläge"

    cards: list[str] = []
    for i, item in enumerate(suggestions, start=1):
        reply_text = html.escape(str(item["reply"]))
        reason = html.escape(str(item["reason"]))
        if item.get("fallback"):
            game_url = html.escape(str(item["url"]), quote=True)
            cards.append(
                f"""
                <div style="border:1px solid #3e332c;border-radius:12px;padding:16px;margin-bottom:14px;background:#211a17;">
                  <div style="font-size:13px;color:#beaea2;margin-bottom:8px;"><strong>#{i} · {reason}</strong></div>
                  <div style="font-size:14px;color:#f9f4ec;background:#2d2420;padding:12px;border-radius:8px;margin-bottom:12px;white-space:pre-wrap;">{reply_text}</div>
                  <a href="{game_url}" style="color:#ff7c0d;text-decoration:none;font-size:13px;">Spielseite und aktive Codes ↗</a>
                </div>
                """.strip()
            )
            continue

        author = html.escape(str(item["author"]))
        post_url = html.escape(str(item["url"]), quote=True)
        post_text = html.escape(str(item["text"])[:240])
        intent_url = html.escape(str(item["intentUrl"]), quote=True)
        cards.append(
            f"""
            <div style="border:1px solid #3e332c;border-radius:12px;padding:16px;margin-bottom:14px;background:#211a17;">
              <div style="font-size:13px;color:#beaea2;margin-bottom:6px;">
                <strong>#{i} · @{author}</strong> · {reason} ·
                <a href="{post_url}" style="color:#ff7c0d;text-decoration:none;">Original-Post ansehen</a>
              </div>
              <div style="font-size:14px;color:#f9f4ec;background:#2d2420;padding:10px 12px;border-radius:8px;margin-bottom:10px;">
                {post_text}
              </div>
              <div style="font-size:15px;color:#f9f4ec;margin-bottom:12px;">
                <strong>Vorschlag:</strong><br>{reply_text}
              </div>
              <a href="{intent_url}" style="display:inline-block;background:#ff7c0d;color:#211a17;padding:10px 16px;border-radius:999px;text-decoration:none;font-weight:600;font-size:14px;">
                Auf X antworten ↗
              </a>
            </div>
            """.strip()
        )

    if not cards:
        cards.append(
            '<div style="padding:16px;border-radius:12px;background:#2d2420;border:1px solid #3e332c;color:#f9f4ec;">'
            "Heute sind keine aktiven Codes für Antwortvorschläge verfügbar."
            "</div>"
        )

    searches_html = ""
    if searches:
        links = "".join(
            f'<li style="margin:8px 0;"><a href="{html.escape(str(item["url"]), quote=True)}" style="color:#ff7c0d;text-decoration:none;">{html.escape(str(item["label"]))} ↗</a></li>'
            for item in searches
        )
        searches_html = (
            '<div style="border:1px solid #3e332c;border-radius:12px;padding:16px;margin:18px 0;background:#211a17;color:#f9f4ec;">'
            '<strong style="color:#f9f4ec;">Live-Suchen auf X</strong>'
            f'<ul style="padding-left:20px;margin-bottom:0;">{links}</ul></div>'
        )

    notes_html = ""
    if notes:
        items_li = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
        notes_html = f'<div style="font-size:12px;color:#beaea2;margin-top:16px;"><strong>Hinweise:</strong><ul>{items_li}</ul></div>'

    body = f"""<!doctype html>
<html lang="de">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#120e0c;margin:0;padding:16px;">
  <div style="max-width:640px;margin:0 auto;">
    <h2 style="color:#f9f4ec;margin:0 0 6px;">RBX Codes – Tägliche X Antwort-Liste</h2>
    <p style="color:#beaea2;font-size:14px;margin:0 0 18px;">
      Kopiere einen passenden Text und füge ihn selbst als Antwort auf X ein. Nichts wird automatisch gepostet.
    </p>
    {"".join(cards)}
    {searches_html}
    {notes_html}
  </div>
</body>
</html>"""
    return subject, body

def send_via_mailer(
    subject: str,
    html_body: str,
    *,
    mailer_url: str,
    mailer_secret: str,
    text_body: str = "Bitte öffne diese E-Mail in der HTML-Ansicht, um die 1-Tap-Links für X zu nutzen.",
    opener=None,
) -> dict:
    payload = json.dumps(
        {"subject": subject, "html": html_body, "text": text_body},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        mailer_url.strip(),
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {mailer_secret.strip()}",
            "Content-Type": "application/json",
            "User-Agent": "rbxcodes-reply-list/1.0",
        },
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Mailer HTTP {exc.code}: {err_body}") from None
    if status >= 400:
        raise RuntimeError(f"Mailer returned HTTP {status}: {raw[:300]}")
    try:
        return json.loads(raw) if raw.strip() else {"ok": True}
    except json.JSONDecodeError:
        return {"ok": True}


def run(args, *, fetcher=None, opener=None, sleeper=None, sender=None, now: datetime | None = None) -> dict:
    now = now or utc_now()
    root = Path(args.root)
    games = load_games(root, live=not args.offline, fetcher=fetcher)
    bearer = env_token("X_BEARER_TOKEN")

    tweets, notes = collect_candidate_tweets(
        bearer_token=bearer,
        opener=opener,
        sleeper=sleeper,
        max_items=int(getattr(args, "limit", 10)),
    )

    suggestions: list[dict] = []
    for idx, tweet in enumerate(tweets):
        reply_text, reason = suggest_reply(tweet, games, index=idx)
        suggestions.append(
            {
                "id": tweet["id"],
                "author": tweet["author"],
                "text": tweet["text"],
                "url": tweet["url"],
                "reply": reply_text,
                "reason": reason,
                "intentUrl": build_intent_url(tweet["id"], reply_text),
            }
        )

    searches: list[dict] = []
    if not suggestions:
        fallback, searches = build_fallback_suggestions(games, limit=8, rotation=now.timetuple().tm_yday)
        suggestions = fallback
        if fallback:
            notes.append("X-Posts waren nicht abrufbar. Die Antworttexte basieren auf den neuesten aktiven Codes aus dem lokalen Tagesbestand.")
        else:
            notes.append("X-Posts waren nicht abrufbar und es liegen keine aktiven Codes für den Fallback vor.")

    subject, html_body = render_html_email(suggestions, notes, now=now, searches=searches)
    out_path = root / "output" / "social" / "x-reply-list-preview.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_body, encoding="utf-8")

    # Never log email addresses or secrets in public workflow logs!
    print(f"Prepared X reply list: {len(suggestions)} suggestions (notes={len(notes)}).")
    for item in suggestions[:5]:
        print(f"  - {item['reason']}")

    if args.dry_run:
        return {"count": len(suggestions), "sent": False, "dryRun": True, "previewPath": str(out_path), "notes": notes}

    mailer_url = env_token("MAILER_URL")
    mailer_secret = env_token("MAILER_SECRET")

    missing = []
    if not mailer_url:
        missing.append("MAILER_URL")
    if not mailer_secret:
        missing.append("MAILER_SECRET")

    if missing:
        print(f"Email delivery skipped: missing repo secret(s): {', '.join(missing)}.")
        return {"count": len(suggestions), "sent": False, "missingSecrets": missing, "notes": notes}

    send_fn = sender or send_via_mailer
    send_fn(
        subject,
        html_body,
        mailer_url=mailer_url,
        mailer_secret=mailer_secret,
    )
    print("X reply list email sent successfully via Cloudflare Worker (recipient redacted).")
    return {"count": len(suggestions), "sent": True, "notes": notes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and email daily X reply suggestions (never auto-posts)")
    add_common_args(parser)
    parser.add_argument("--limit", type=int, default=10, help="Max reply suggestions per email")
    args = parser.parse_args(argv)
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
