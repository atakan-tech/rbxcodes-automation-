"""Public captions for X, Pinterest, TikTok, and Instagram."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from privacy import assert_public_text
from site_slugs import canonical_slug, fix_url

SITE = "https://rbxcodes.online"
FALLBACK_REWARD = "in-game rewards"

# Selina's 10 X post templates (no link in main post; link goes in the self-reply).
X_POST_TEMPLATES: tuple[str, ...] = (
    "🚨 NEW {GAME} code!\n{CODE}\nReward: {REWARD}\nRedeem it fast before it expires! #Roblox {GAME_TAG}",
    "{GAME} just dropped a fresh code 🔥\n👉 {CODE}\nYou get: {REWARD}\nTell a friend who plays!",
    "Free {REWARD} in {GAME} 🎁\nCode: {CODE}\nCopy, paste, enjoy. #Roblox",
    "⚡ Just found: new {GAME} code\n{CODE} = {REWARD}\nGot there first? Drop a 🔥 if it worked for you.",
    "Your daily {GAME} freebie is here 👀\n{CODE}\nReward: {REWARD}\nDon't sleep on this one! #Roblox {GAME_TAG}",
    "New code alert for {GAME} players 📢\n{CODE} → {REWARD}\nWho's redeeming? 🙋",
    "Don't miss this! 🎮\n{GAME}: {CODE}\n{REWARD} for free. Codes can expire anytime, so grab it now ⏰",
    "Fresh. Working. Free. ✅\n{GAME} code: {CODE}\nReward: {REWARD}\nFollow + 🔔 for the next one! #Roblox",
    "Psst, {GAME} fans 🤫\nA new code just went live:\n{CODE}\nGives you {REWARD}. You're welcome 😎",
    "💥 {GAME} x FREE {REWARD}\nCode: {CODE}\nRedeem now, check the replies for more codes!\n#Roblox {GAME_TAG}",
)


def month_year(now: datetime | None = None) -> str:
    stamp = now or datetime.now(timezone.utc)
    return stamp.strftime("%B %Y")


def game_tag(game: dict) -> str:
    raw = game.get("name") or game.get("slug") or "Roblox"
    cleaned = re.sub(r"[^A-Za-z0-9]+", " ", str(raw)).strip()
    parts = [p for p in cleaned.split() if p]
    if not parts:
        return "#Roblox"
    camel = "".join(p[0].upper() + p[1:] if len(p) > 1 else p.upper() for p in parts)
    return "#" + camel


def _code_list(game: dict, limit: int = 4) -> list[str]:
    return [c["code"] for c in (game.get("codes") or [])[:limit]]


def _variant_index(game: dict, count: int, salt: str = "") -> int:
    codes = ",".join(sorted(c["code"] for c in (game.get("codes") or [])))
    key = f"{salt}:{game.get('slug', '')}:{codes}".encode("utf-8")
    return int(hashlib.sha256(key).hexdigest()[:8], 16) % count


def _clean_reward(raw_reward: str | None) -> str:
    text = re.sub(r"\s+", " ", str(raw_reward or "")).strip()
    if not text or text.lower() in {"unknown", "n/a", "none", "-", "tbd", "reward", "rewards"}:
        return FALLBACK_REWARD
    return text


def select_x_code(game: dict, *, code_item: dict | None = None) -> dict:
    """Pick the best single code item strictly from this game."""
    if code_item and code_item.get("code"):
        return {
            "code": str(code_item["code"]).strip(),
            "reward": _clean_reward(code_item.get("reward")),
        }
    codes = list(game.get("codes") or [])
    if not codes:
        raise ValueError(f"Game {game.get('slug') or game.get('name')} has no codes")
    fresh_upper = {str(c).upper() for c in (game.get("newCodes") or [])}

    def rank(item: dict) -> tuple[int, int, int]:
        code_str = str(item.get("code") or "").strip()
        is_fresh = 1 if (not fresh_upper or code_str.upper() in fresh_upper) else 0
        has_reward = 1 if _clean_reward(item.get("reward")) != FALLBACK_REWARD else 0
        not_pure_digits = 1 if not code_str.isdigit() else 0
        return (is_fresh, has_reward, not_pure_digits)

    chosen = max(codes, key=rank)
    return {
        "code": str(chosen["code"]).strip(),
        "reward": _clean_reward(chosen.get("reward")),
    }


def x_caption_with_meta(
    game: dict,
    now: datetime | None = None,
    *,
    last_template_index: int | None = None,
    code_item: dict | None = None,
) -> tuple[str, int, str]:
    """Render an X root post using Selina's 10 templates (no link in main post).

    Returns (text, template_index, chosen_code).
    """
    picked = select_x_code(game, code_item=code_item)
    code = picked["code"]
    reward = picked["reward"]
    name = str(game["name"]).strip()
    tag = game_tag(game)

    idx = _variant_index(game, len(X_POST_TEMPLATES), salt=f"x10:{code}")
    if last_template_index is not None and idx == int(last_template_index) % len(X_POST_TEMPLATES):
        idx = (idx + 1) % len(X_POST_TEMPLATES)

    template = X_POST_TEMPLATES[idx]
    text = template.format(GAME=name, CODE=code, REWARD=reward, GAME_TAG=tag)

    if len(text) > 280 and len(reward) > 40:
        short_reward = reward[:37].rstrip(" ,.;:-") + "..."
        text = template.format(GAME=name, CODE=code, REWARD=short_reward, GAME_TAG=tag)

    if len(text) > 280:
        short_name = name[:60].rstrip()
        text = f"🚨 NEW {short_name} code!\n{code}\nReward: {FALLBACK_REWARD}\n#Roblox {tag}"
    if len(text) > 280:
        text = f"🚨 NEW {name[:50].rstrip()} code!\n{code}\n#Roblox"

    return assert_public_text(text, label="X caption"), idx, code


def x_caption(
    game: dict,
    now: datetime | None = None,
    *,
    last_template_index: int | None = None,
    code_item: dict | None = None,
) -> str:
    text, _, _ = x_caption_with_meta(
        game,
        now,
        last_template_index=last_template_index,
        code_item=code_item,
    )
    return text


def x_reply_caption(game: dict) -> str:
    """Self-reply under the X code post carrying the game's link."""
    slug = str(game["slug"]).strip()
    name = str(game["name"]).strip()
    url = fix_url(str(game.get("url") or f"{SITE}/codes/{slug}"), game.get("name"))
    total = int(game.get("activeCount") or len(game.get("codes") or []) or 1)
    if total > 1:
        text = f"All {total} working {name} codes + rewards (updated daily):\n{url}"
    else:
        text = f"Full {name} codes list + rewards (updated daily):\n{url}"
    if len(text) > 280:
        text = f"More working {name[:60].rstrip()} codes:\n{url}"
    return assert_public_text(text, label="X reply caption")


def x_expired_caption(game: dict, expired_codes: list[str]) -> str:
    """Daily 'Expired codes of the day' root post (single game, no link)."""
    name = str(game["name"]).strip()
    tag = game_tag(game)
    shown = [str(c).strip() for c in expired_codes if str(c).strip()][:4]
    if not shown:
        raise ValueError("expired_codes must not be empty")
    lines = "\n".join(f"❌ {c}" for c in shown)
    text = (
        f"⛔ Expired {name} codes of the day — stop trying these!\n"
        f"{lines}\n\n"
        f"Save your time — working codes are in the reply 👇\n"
        f"#Roblox {tag}"
    )
    if len(text) > 280:
        lines = "\n".join(f"❌ {c}" for c in shown[:3])
        text = (
            f"⛔ Expired {name[:55].rstrip()} codes:\n"
            f"{lines}\n\n"
            f"Working codes in the reply 👇 #Roblox"
        )
    return assert_public_text(text, label="X expired caption")


def x_expired_reply_caption(game: dict) -> str:
    """Self-reply under the expired-codes post linking to still-working codes for that game."""
    slug = str(game["slug"]).strip()
    name = str(game["name"]).strip()
    url = fix_url(str(game.get("url") or f"{SITE}/codes/{slug}"), game.get("name"))
    text = f"Still-working {name} codes (verified daily):\n{url}"
    if len(text) > 280:
        text = f"Working {name[:60].rstrip()} codes:\n{url}"
    return assert_public_text(text, label="X expired reply caption")


PIN_TITLE_MAX = 70
PIN_DESC_MAX = 220
PIN_UTM = "utm_source=pinterest"

# Grok 4.7's 4 honest Pinterest templates: (title, description).
PINTEREST_TEMPLATES: tuple[tuple[str, str], ...] = (
    (
        "{Game} Codes ({Month} {Year})",
        "{N} {Game} codes for {Month} {Year}. Top: {TopCode}{RewardClause}. Cross-checked daily from public sources, not tested in-game. {URL}",
    ),
    (
        "How to Redeem {Game} Codes",
        "Where to enter {Game} codes, plus {N} codes for {Month} {Year}. Includes {TopCode}. Cross-checked daily from public sources. {URL}",
    ),
    (
        "{Game} Code: {TopCode}",
        "{TopCode} is a listed {Game} code{RewardClause}. {More} more for {Month} {Year}. Not tested in-game — a code may already be expired. {URL}",
    ),
    (
        "New {Game} Codes | {Month} {Year}",
        "Updated {Game} code list for {Month} {Year}. {N} codes, led by {TopCode}. Cross-checked daily across public sources. {URL}",
    ),
)


def pinterest_url(game: dict) -> str:
    slug = str(game.get("slug") or "").strip()
    url = fix_url(str(game.get("url") or f"{SITE}/codes/{slug}"), game.get("name"))
    url = re.sub(r"([?&])(?:src|utm_source)=[^&#]*&?", r"\1", url).rstrip("?&")
    return url + ("&" if "?" in url else "?") + PIN_UTM


def _pin_index(game: dict) -> int:
    return _variant_index(game, len(PINTEREST_TEMPLATES), salt="pin-tpl")


def _pin_fields(game: dict, now: datetime | None) -> dict:
    stamp = now or datetime.now(timezone.utc)
    codes = game.get("codes") or []
    top = codes[0] if codes else {}
    reward = _clean_reward(top.get("reward"))
    return {
        "Game": str(game["name"]).strip(),
        "Month": stamp.strftime("%B"),
        "Year": stamp.strftime("%Y"),
        "TopCode": str(top.get("code") or "").strip(),
        "Reward": reward,
        "N": str(len(codes)),
        "More": str(max(len(codes) - 1, 0)),
        "URL": pinterest_url(game),
    }


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rstrip()
    if " " in cut:
        cut = cut[: cut.rfind(" ")].rstrip(" ,.:;|-")
    return cut + "…"


def pinterest_title(game: dict, now: datetime | None = None, index: int | None = None) -> str:
    idx = _pin_index(game) if index is None else index
    f = _pin_fields(game, now)
    title = PINTEREST_TEMPLATES[idx][0].format(**f)
    if len(title) > PIN_TITLE_MAX:
        short = dict(f, Game=_trim(f["Game"], 40))
        title = _trim(PINTEREST_TEMPLATES[idx][0].format(**short), PIN_TITLE_MAX)
    return assert_public_text(title, label="Pinterest title")


def pinterest_caption(game: dict, now: datetime | None = None, index: int | None = None) -> str:
    idx = _pin_index(game) if index is None else index
    f = _pin_fields(game, now)
    tpl = PINTEREST_TEMPLATES[idx][1]
    url = f["URL"]
    text = tpl.format(RewardClause=f" ({f['Reward']})", **f)
    if len(text) > PIN_DESC_MAX:
        text = tpl.format(RewardClause="", **f)
    if len(text) > PIN_DESC_MAX:
        body = text[: -len(url)].rstrip()
        body = _trim(body, PIN_DESC_MAX - len(url) - 1)
        text = f"{body} {url}"
    return assert_public_text(text, label="Pinterest caption")


def _rotating_caption(game: dict, now: datetime | None, salt: str) -> str | None:
    """Rotating caption from ai-templates.json; None means use the old fixed text."""
    try:
        from templates import pick_caption

        day = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        count = len([c for c in (game.get("codes") or []) if c.get("code")]) or None
        text = pick_caption(game["name"], month_year(now), count, f"{salt}:{game.get('slug', '')}:{day}")
        return text.strip() or None
    except Exception:
        return None


def tiktok_caption(game: dict, now: datetime | None = None) -> str:
    codes = game.get("codes") or []
    reward = next((_clean_reward(c.get("reward")) for c in codes if c.get("reward")), FALLBACK_REWARD)
    slug = canonical_slug(game["slug"], game.get("name"))
    text = (
        f"All {len(codes)} working {game['name']} codes for {reward} ({month_year(now)})! 🎁 "
        f"Full list & 1-click copy: rbxcodes.online/codes/{slug} (link in bio) "
        f"{game_tag(game)} #RobloxCodes #Roblox"
    )
    return assert_public_text(text, label="TikTok caption")


def instagram_reel_caption(game: dict, now: datetime | None = None) -> str:
    link = f"{SITE}/codes/{canonical_slug(game['slug'], game.get('name'))}"
    rotating = _rotating_caption(game, now, "instagram")
    if rotating:
        text = f"{rotating}\nAll working codes: {link}"
    else:
        text = (
            f"NEW {game['name']} codes ({month_year(now)})!\n"
            f"All working codes: {link}\n"
            f"#RobloxCodes {game_tag(game)} #Roblox #RobloxReels"
        )
    return assert_public_text(text, label="Instagram Reel caption")


def instagram_feed_caption(games: list[dict], now: datetime | None = None) -> str:
    names = ", ".join(g["name"] for g in games[:5])
    text = (
        f"Top Roblox games with working codes ({month_year(now)}): {names}.\n"
        f"Copy every code in 1 tap: {SITE}\n"
        f"#RobloxCodes #Roblox #RobloxGames"
    )
    return assert_public_text(text, label="Instagram feed caption")
