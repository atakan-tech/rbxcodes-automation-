"""Load the rbxcodes game catalog and choose which games a job tracks."""

from __future__ import annotations

import json
from pathlib import Path


def load_catalog(path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    games = data["games"] if isinstance(data, dict) else data
    cleaned = []
    for game in games:
        cleaned.append(
            {
                "universeId": int(game["universeId"]),
                "placeId": int(game["placeId"]),
                "slug": str(game["slug"]),
                "name": str(game["name"]),
                "curated": bool(game.get("curated")),
            }
        )
    return cleaned


def select_tracked_games(games, *, include_curated=True, extra_limit=0) -> list[dict]:
    """Curated games first, then the next catalog entries.

    "Top" games are the following entries in config/games-catalog.json
    after the curated list. The catalog order is the site's order.
    """
    curated = [game for game in games if game.get("curated")] if include_curated else []
    curated_ids = {game["universeId"] for game in curated}
    extras = []
    seen = set(curated_ids)
    for game in games:
        universe_id = game["universeId"]
        if universe_id in seen:
            continue
        if len(extras) >= extra_limit:
            break
        extras.append(game)
        seen.add(universe_id)
    return curated + extras


def select_trending_and_tracked_games(
    games,
    *,
    include_curated: bool = True,
    extra_limit: int = 50,
    monthly_top_games: list[dict] | None = None,
    primary_index_games: list[dict] | None = None,
    top_playing_limit: int = 50,
) -> list[dict]:
    """Select curated + top trending + top active-player + catalog games without duplicates.

    Priority order:
    1. Curated games from config/games-catalog.json
    2. Monthly trending/fastest-growing games from data/monthly-top.json
    3. Highest active-player games from data/primary-sources-index.json
    4. Next extra_limit games from config/games-catalog.json
    """
    by_uid = {int(game["universeId"]): game for game in games}
    by_slug = {str(game["slug"]).casefold(): game for game in games}

    selected: list[dict] = []
    seen: set[int] = set()

    def _add(game: dict) -> None:
        uid = int(game["universeId"])
        if uid in seen:
            return
        seen.add(uid)
        selected.append(game)

    if include_curated:
        for game in games:
            if game.get("curated"):
                _add(game)

    for item in monthly_top_games or []:
        if not isinstance(item, dict):
            continue
        uid = int(item.get("universeId") or 0)
        slug = str(item.get("slug") or "").strip().casefold()
        matched = by_uid.get(uid) or (by_slug.get(slug) if slug else None)
        if matched:
            _add(matched)
        elif uid > 0 and slug:
            _add(
                {
                    "universeId": uid,
                    "placeId": int(item.get("placeId") or 0),
                    "slug": str(item["slug"]),
                    "name": str(item.get("name") or item["slug"]),
                    "curated": False,
                }
            )

    if top_playing_limit > 0 and primary_index_games:
        ranked_playing = sorted(
            (g for g in primary_index_games if isinstance(g, dict) and int(g.get("universeId") or 0) > 0),
            key=lambda g: (-int(g.get("playing") or 0), str(g.get("slug") or "")),
        )
        added_playing = 0
        for item in ranked_playing:
            if added_playing >= top_playing_limit:
                break
            uid = int(item["universeId"])
            slug = str(item.get("slug") or "").strip().casefold()
            matched = by_uid.get(uid) or (by_slug.get(slug) if slug else None)
            if matched and matched["universeId"] not in seen:
                _add(matched)
                added_playing += 1

    extras_added = 0
    for game in games:
        if extras_added >= max(0, int(extra_limit)):
            break
        if int(game["universeId"]) in seen:
            continue
        _add(game)
        extras_added += 1

    return selected
