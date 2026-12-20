"""Public captions for X, Pinterest, TikTok, and Instagram."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from privacy import assert_public_text

SITE = "https://rbxcodes.online"


def month_year(now: datetime | None = None) -> str:
    stamp = now or datetime.now(timezone.utc)
    return stamp.strftime("%B %Y")


def game_tag(game: dict) -> str:
    raw = game.get("slug") or game.get("name") or "roblox"
    return "#" + re.sub(r"[^A-Za-z0-9]", "", raw.title().replace("-", ""))


def _code_list(game: dict, limit: int = 4) -> list[str]:
    return [c["code"] for c in (game.get("codes") or [])[:limit]]


def x_caption(game: dict, now: datetime | None = None) -> str:
    codes = _code_list(game, 4)
    total = len(game.get("codes") or [])
    shown = len(codes)
    lines = [
        f"{game['name']} codes ({month_year(now)})",
        "",
        f"{shown} of {total} working codes right now:",
        *codes,
        "",
        f"All {total} codes + rewards:",
        f"{SITE}/codes/{game['slug']}",
        "",
        f"#RobloxCodes {game_tag(game)} #Roblox",
    ]
    text = "\n".join(lines)
    if len(text) > 280:
        text = (
            f"{game['name']} codes ({month_year(now)})\n\n"
            f"{total} working codes:\n{SITE}/codes/{game['slug']}\n\n"
            f"#RobloxCodes #Roblox"
        )
    return assert_public_text(text, label="X caption")


def pinterest_title(game: dict, now: datetime | None = None) -> str:
    title = f"{game['name']} Roblox Codes ({month_year(now)})"
    return assert_public_text(title[:100], label="Pinterest title")


def pinterest_caption(game: dict, now: datetime | None = None) -> str:
    codes = _code_list(game, 3)
    extra = " & more" if len(game.get("codes") or []) > len(codes) else ""
    copied = ", ".join(codes)
    total = len(game.get("codes") or [])
    text = (
        f"All {total} working {game['name']} Roblox codes ({month_year(now)})! "
        f"Copy {copied}{extra} in 1 tap on rbxcodes.online. "
        f"#RobloxCodes {game_tag(game)} #Roblox"
    )
    return assert_public_text(text, label="Pinterest caption")


def tiktok_caption(game: dict, now: datetime | None = None) -> str:
    text = (
        f"NEW {game['name']} codes ({month_year(now)})! "
        f"All working codes on rbxcodes.online "
        f"#RobloxCodes {game_tag(game)} #Roblox #RobloxTikTok"
    )
    return assert_public_text(text, label="TikTok caption")


def instagram_reel_caption(game: dict, now: datetime | None = None) -> str:
    text = (
        f"NEW {game['name']} codes ({month_year(now)})!\n"
        f"All working codes: {SITE}/codes/{game['slug']}\n"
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
