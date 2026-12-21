"""Public captions for X, Pinterest, TikTok, and Instagram."""

from __future__ import annotations

import hashlib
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


def _variant_index(game: dict, count: int, salt: str = "") -> int:
    codes = ",".join(sorted(c["code"] for c in (game.get("codes") or [])))
    key = f"{salt}:{game.get('slug', '')}:{codes}".encode("utf-8")
    return int(hashlib.sha256(key).hexdigest()[:8], 16) % count


def x_caption(game: dict, now: datetime | None = None) -> str:
    codes = _code_list(game, 4)
    total = len(game.get("codes") or [])
    shown = len(codes)
    url = f"{SITE}/codes/{game['slug']}"
    tag = game_tag(game)
    my = month_year(now)
    name = game["name"]
    code_block = "\n".join(codes)

    templates = [
        f"{name} codes ({my})\n\n{shown} of {total} working codes right now:\n{code_block}\n\nAll {total} codes + rewards:\n{url}\n\n#RobloxCodes {tag} #Roblox",
        f"Fresh {name} Roblox codes ({my}):\n{code_block}\n\nFull list ({total} active) + rewards:\n{url}\n\n{tag} #RobloxCodes",
        f"Playing {name}? Grab these working codes ({my}):\n{code_block}\n\nCopy all {total} codes in 1 tap:\n{url}\n\n#Roblox {tag} #RobloxCodes",
        f"{total} active {name} codes verified for {my}!\n\nTop picks:\n{code_block}\n\nSee every reward:\n{url}\n\n#RobloxCodes {tag}",
        f"Updated {name} code list ({my}):\n{code_block}\n\nCheck all {total} working codes before they expire:\n{url}\n\n{tag} #Roblox",
        f"Don't miss these {name} rewards ({my}):\n{code_block}\n\nAll {total} verified codes:\n{url}\n\n#RobloxCodes #Roblox {tag}",
    ]
    text = templates[_variant_index(game, len(templates), salt="x")]
    if len(text) > 280:
        text = (
            f"{name} codes ({my})\n\n"
            f"{total} working codes:\n{url}\n\n"
            f"#RobloxCodes {tag} #Roblox"
        )
    if len(text) > 280:
        text = (
            f"{name} codes ({my})\n\n"
            f"{total} working codes:\n{url}\n\n"
            f"#RobloxCodes #Roblox"
        )
    return assert_public_text(text, label="X caption")


def pinterest_title(game: dict, now: datetime | None = None) -> str:
    my = month_year(now)
    name = game["name"]
    total = len(game.get("codes") or [])
    titles = [
        f"{name} Roblox Codes ({my})",
        f"{total} Working {name} Codes ({my})",
        f"New {name} Codes – {my} List",
        f"{name} Free Rewards & Codes ({my})",
    ]
    title = titles[_variant_index(game, len(titles), salt="pin-title")]
    return assert_public_text(title[:100], label="Pinterest title")


def pinterest_caption(game: dict, now: datetime | None = None) -> str:
    codes = _code_list(game, 3)
    extra = " & more" if len(game.get("codes") or []) > len(codes) else ""
    copied = ", ".join(codes)
    total = len(game.get("codes") or [])
    my = month_year(now)
    name = game["name"]
    tag = game_tag(game)

    templates = [
        f"All {total} working {name} Roblox codes ({my})! Copy {copied}{extra} in 1 tap on rbxcodes.online. #RobloxCodes {tag} #Roblox",
        f"Looking for {name} codes in {my}? Try {copied}{extra} — {total} verified active codes updated daily on rbxcodes.online. {tag} #RobloxCodes",
        f"Unlock free rewards in {name} ({my}): {copied}{extra}. See all {total} active codes + expiry status on rbxcodes.online! #Roblox {tag}",
        f"Updated {my} list of {total} active {name} codes! Redeem {copied}{extra} now on rbxcodes.online. #RobloxCodes {tag}",
        f"{name} players: {total} working codes live for {my}, including {copied}{extra}. One-tap copy on rbxcodes.online! {tag} #Roblox",
        f"Fresh {name} Roblox codes ({my}) — {copied}{extra} ({total} total active). Verified rewards list on rbxcodes.online. #RobloxCodes #Roblox {tag}",
    ]
    text = templates[_variant_index(game, len(templates), salt="pin-cap")]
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
