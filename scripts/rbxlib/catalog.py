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

    "Top" games are the following entries in ``config/games-catalog.json``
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
