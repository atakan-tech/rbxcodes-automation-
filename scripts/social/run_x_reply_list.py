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

CODE_ASK_RE = re.compile(
    r"(?i)\b(any\s+\w*\s*codes?|need\s+a?\s*code|got\s+any\s+codes?|working\s+codes?|new\s+codes?\?|looking\s+for\s+.*codes?|anyone\s+have\s+.*codes?|drop\s+.*codes?)\b"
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


def render_html_email(suggestions: list[dict], notes: list[str], now: datetime | None = None) -> tuple[str, str]:
    now = now or utc_now()
    date_label = now.strftime("%d.%m.%Y")
    subject = f"RBX Codes – X Antwort-Liste ({date_label}) · {len(suggestions)} Vorschläge"

    cards: list[str] = []
    for i, item in enumerate(suggestions, start=1):
        author = html.escape(str(item["author"]))
        post_url = html.escape(str(item["url"]), quote=True)
        post_text = html.escape(str(item["text"])[:240])
        reply_text = html.escape(str(item["reply"]))
        reason = html.escape(str(item["reason"]))
        intent_url = html.escape(str(item["intentUrl"]), quote=True)
        cards.append(
            f"""
            <div style="border:1px solid #e2e8f0;border-radius:12px;padding:16px;margin-bottom:14px;background:#ffffff;">
              <div style="font-size:13px;color:#64748b;margin-bottom:6px;">
                <strong>#{i} · @{author}</strong> · {reason} ·
                <a href="{post_url}" style="color:#2563eb;text-decoration:none;">Original-Post ansehen</a>
              </div>
              <div style="font-size:14px;color:#334155;background:#f8fafc;padding:10px 12px;border-radius:8px;margin-bottom:10px;">
                {post_text}
              </div>
              <div style="font-size:15px;color:#0f172a;margin-bottom:12px;">
                <strong>Vorschlag:</strong><br>{reply_text}
              </div>
              <a href="{intent_url}" style="display:inline-block;background:#0f172a;color:#ffffff;padding:10px 16px;border-radius:999px;text-decoration:none;font-weight:600;font-size:14px;">
                Auf X antworten ↗
              </a>
            </div>
            """.strip()
        )

    if not cards:
        cards.append(
            '<div style="padding:16px;border-radius:12px;background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;">'
            "Heute konnten keine frischen X-Posts abgerufen werden. Prüfe die Hinweise unten."
            "</div>"
        )

    notes_html = ""
    if notes:
        items_li = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
        notes_html = f'<div style="font-size:12px;color:#64748b;margin-top:16px;"><strong>Hinweise:</strong><ul>{items_li}</ul></div>'

    body = f"""<!doctype html>
<html lang="de">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f1f5f9;margin:0;padding:16px;">
  <div style="max-width:640px;margin:0 auto;">
    <h2 style="color:#0f172a;margin:0 0 6px;">RBX Codes – Tägliche X Antwort-Liste</h2>
    <p style="color:#475569;font-size:14px;margin:0 0 18px;">
      Tippe bei einer passenden Antwort auf <strong>Auf X antworten</strong>. X öffnet sich mit dem fertigen Text — du drückst nur noch auf Antworten. Es wird nichts automatisch gepostet.
    </p>
    {"".join(cards)}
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

    subject, html_body = render_html_email(suggestions, notes, now=now)
    out_path = root / "output" / "social" / "x-reply-list-preview.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_body, encoding="utf-8")

    # Never log email addresses or secrets in public workflow logs!
    print(f"Prepared X reply list: {len(suggestions)} suggestions (notes={len(notes)}).")
    for item in suggestions[:5]:
        print(f"  - @{item['author']} ({item['reason']})")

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
