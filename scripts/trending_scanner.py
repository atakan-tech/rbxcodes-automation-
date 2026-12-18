#!/usr/bin/env python3
"""Find trending Roblox games not yet present in the site's game catalog."""

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
GAMES_FILE = ROOT / os.getenv("GAMES_FILE", "data/games.json")
OUTPUT_FILE = ROOT / "data/trending-candidates.json"

SEARCH_URL = "https://apis.roblox.com/search-api/omni-search"
THUMBNAIL_URL = "https://thumbnails.roblox.com/v1/games/icons"

KEYWORDS = [
    "obby", "simulator", "tycoon", "roleplay", "horror",
    "anime", "tower defense", "battlegrounds", "survival",
    "racing", "football", "bedwars", "pet simulator",
    "fighting", "escape", "fashion", "survive"
]

USER_AGENT = "RBXCodes-TrendingScanner/1.0 (https://rbxcodes.online)"
REQUEST_TIMEOUT = 20
SESSION_ID = str(uuid.uuid4())
MIN_PLAYING = int(os.getenv("TRENDING_MIN_PLAYING", "1000"))
MAX_CANDIDATES = int(os.getenv("TRENDING_MAX_CANDIDATES", "100"))

def request_json(url):
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))

def load_json(path, default):
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        print(f"Datei nicht gefunden: {path}")
        return default
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Fehler beim Lesen von {path}: {exc}")
        return default

def normalize_name(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())

def collect_existing_games(data):
    ids = set()
    names = set()

    def walk(value):
        if isinstance(value, dict):
            for key in ("universeId", "universe_id", "id"):
                item = value.get(key)
                if item is not None and str(item).isdigit():
                    ids.add(str(item))

            for key in ("name", "title", "gameName"):
                item = value.get(key)
                if isinstance(item, str) and item.strip():
                    names.add(normalize_name(item))

            for child in value.values():
                walk(child)

        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(data)
    return ids, names

def search_games(keyword):
    params = urlencode({
        "searchQuery": keyword,
        "sessionId": SESSION_ID,
        "pageType": "all",
    })
    url = f"{SEARCH_URL}?{params}"

    try:
        result = request_json(url)
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        print(f"Roblox-Suche fehlgeschlagen ({keyword}): {exc}")
        return []

    games = []
    for group in result.get("searchResults") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("contents") or []:
            if not isinstance(item, dict):
                continue
            content_type = item.get("contentGroupType") or group.get("contentGroupType")
            if content_type == "Game":
                games.append(item)
    return games

def get_icons(universe_ids):
    if not universe_ids:
        return {}

    params = urlencode({
        "universeIds": ",".join(str(item) for item in universe_ids),
        "size": "256x256",
        "format": "Png",
        "isCircular": "false",
    })

    try:
        result = request_json(f"{THUMBNAIL_URL}?{params}")
        return {
            str(item.get("targetId")): item.get("imageUrl")
            for item in result.get("data", [])
            if item.get("imageUrl")
        }
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        print(f"Icon-Abfrage fehlgeschlagen: {exc}")
        return {}

def parse_game(game):
    universe_id = game.get("universeId")
    root_place_id = game.get("rootPlaceId")

    if not universe_id or not root_place_id:
        return None

    try:
        playing = int(game.get("playerCount") or 0)
    except (TypeError, ValueError):
        playing = 0

    return {
        "universeId": str(universe_id),
        "placeId": str(root_place_id),
        "name": str(game.get("name") or "Unbekannt"),
        "description": str(game.get("description") or "")[:500],
        "playing": playing,
        "visits": game.get("visits", 0),
        "created": game.get("created"),
        "updated": game.get("updated"),
        "creatorName": (
            game.get("creator", {}).get("name")
            if isinstance(game.get("creator"), dict)
            else None
        ),
        "link": f"https://www.roblox.com/games/{root_place_id}",
        "icon": None,
        "foundAt": datetime.now(timezone.utc).isoformat(),
        "source": "Roblox omni-search API",
    }

def main():
    existing_data = load_json(GAMES_FILE, {})
    existing_ids, existing_names = collect_existing_games(existing_data)

    print(f"Bestehende Spiele-IDs: {len(existing_ids)}")
    print("Suche nach neuen Roblox-Spielen ...")

    candidates = {}

    for keyword in KEYWORDS:
        print(f"Suche: {keyword}")

        for raw_game in search_games(keyword):
            game = parse_game(raw_game)
            if not game:
                continue

            if game["playing"] < MIN_PLAYING:
                continue

            if game["universeId"] in existing_ids:
                continue

            if normalize_name(game["name"]) in existing_names:
                continue

            current = candidates.get(game["universeId"])

            if current is None or game["playing"] > current["playing"]:
                candidates[game["universeId"]] = game

        time.sleep(0.7)

    sorted_candidates = sorted(
        candidates.values(),
        key=lambda item: item["playing"],
        reverse=True,
    )[:MAX_CANDIDATES]

    icons = get_icons([item["universeId"] for item in sorted_candidates])

    for game in sorted_candidates:
        game["icon"] = icons.get(game["universeId"])

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    output = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "source": "Roblox omni-search API",
        "count": len(sorted_candidates),
        "candidates": sorted_candidates,
    }

    OUTPUT_FILE.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"{len(sorted_candidates)} neue Kandidaten gespeichert.")
    print(f"Datei: {OUTPUT_FILE}")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Unerwarteter Fehler: {exc}", file=sys.stderr)
        sys.exit(1)
