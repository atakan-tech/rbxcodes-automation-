#!/usr/bin/env python3
"""Discover fast-rising Roblox games that already publish real active codes.

Uses public Roblox explore sorts, omni-search, and official game descriptions.
No API keys or paid services. Qualifying games are written into the existing
catalog, slug registries, and codes files so the scanner workflows can keep
checking them.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.discovery import (  # noqa: E402
    DEFAULT_SEARCH_QUERIES,
    apply_discoveries,
    collect_candidates,
    fetch_descriptions,
    load_known_games,
    qualify_games,
)
from rbxlib.http import Client  # noqa: E402
from rbxlib.io import write_json  # noqa: E402
from rbxlib.runtime import repo_root_from, utc_now  # noqa: E402

DEFAULT_MAX_GAMES = 8
DEFAULT_SCAN_LIMIT = 120
DEFAULT_MIN_PLAYING = 40


def run(
    root: Path,
    *,
    dry_run: bool = False,
    max_games: int = DEFAULT_MAX_GAMES,
    scan_limit: int = DEFAULT_SCAN_LIMIT,
    min_playing: int = DEFAULT_MIN_PLAYING,
    client: Client | None = None,
) -> int:
    client = client or Client(pause=0.45)
    now = utc_now()
    known = load_known_games(root)
    candidates, errors = collect_candidates(client, search_queries=DEFAULT_SEARCH_QUERIES)
    unseen = []
    for game in candidates:
        if int(game.get("playerCount") or 0) < min_playing:
            continue
        if known.contains(
            universe_id=game.get("universeId"),
            place_id=game.get("placeId"),
            name=game.get("name"),
        ):
            continue
        unseen.append(game)
    unseen.sort(
        key=lambda game: (
            0 if "codes" in str(game.get("source") or "") else 1,
            -int(game.get("playerCount") or 0),
            int(game.get("universeId") or 0),
        )
    )
    unseen = unseen[: max(1, int(scan_limit))]

    descriptions = {}
    if unseen:
        try:
            descriptions = fetch_descriptions(
                client,
                [game["universeId"] for game in unseen],
            )
        except Exception as exc:
            errors.append(f"games-api failed: {exc}")

    selected = qualify_games(unseen, descriptions, known, max_games=max_games)
    report = {
        "generatedAt": now,
        "dryRun": dry_run,
        "sources": [
            "https://apis.roblox.com/explore-api/v1/get-sorts",
            "https://apis.roblox.com/search-api/omni-search",
            "https://games.roblox.com/v1/games",
        ],
        "candidateCount": len(candidates),
        "unseenCount": len(unseen),
        "qualifiedCount": len(selected),
        "errors": errors,
        "addedGames": [
            {
                "universeId": game["universeId"],
                "placeId": game["placeId"],
                "slug": game["slug"],
                "name": game["name"],
                "codes": [item["code"] for item in game["codes"]],
                "url": f"https://rbxcodes.online/codes/{game['slug']}",
            }
            for game in selected
        ],
    }

    candidates_doc = {
        "updatedAt": now,
        "source": "Roblox explore sorts and omni-search",
        "count": len(unseen),
        "candidates": [
            {
                "universeId": str(game["universeId"]),
                "placeId": str(game["placeId"]),
                "name": game["name"],
                "link": f"https://www.roblox.com/games/{game['placeId']}",
                "foundAt": now,
                "source": game.get("source") or "roblox",
            }
            for game in unseen
        ],
    }
    write_json(root / "data" / "trending-candidates.json", candidates_doc)
    write_json(root / "reports" / "game-discovery-latest.json", report)

    if dry_run:
        print(
            f"dry-run candidates={len(candidates)} unseen={len(unseen)} "
            f"qualified={len(selected)} errors={len(errors)}"
        )
        return 0

    try:
        result = apply_discoveries(root, selected, now=now)
    except Exception as exc:
        print(f"discovery write failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"candidates={len(candidates)} unseen={len(unseen)} "
        f"qualified={len(selected)} added={result['added']} errors={len(errors)}"
    )
    for error in errors:
        print(f"source warning: {error}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="Repository root")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and qualify without writing catalog changes")
    parser.add_argument("--max-games", type=int, default=DEFAULT_MAX_GAMES)
    parser.add_argument("--scan-limit", type=int, default=DEFAULT_SCAN_LIMIT)
    args = parser.parse_args(argv)
    root = args.root or repo_root_from(__file__)
    max_games = max(1, min(int(args.max_games), 10))
    return run(root, dry_run=args.dry_run, max_games=max_games, scan_limit=args.scan_limit)


if __name__ == "__main__":
    sys.exit(main())
