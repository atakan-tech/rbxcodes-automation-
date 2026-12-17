"""Public URLs stored in the JSON files."""

from __future__ import annotations


def game_urls(game, site_base: str, game_path: str) -> dict:
    slug = game["slug"]
    place_id = game["placeId"]
    path = game_path.format(slug=slug)
    if not path.startswith("/"):
        path = "/" + path
    base = site_base.rstrip("/")
    return {
        "robloxUrl": f"https://www.roblox.com/games/{place_id}",
        "rbxcodesUrl": f"{base}{path}",
    }
