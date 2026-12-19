#!/usr/bin/env python3
"""Check public sources for Roblox codes and write data/codes.json.

Official game descriptions come from the public Roblox games API.
Optional RSS/Atom feeds are listed in config/codes-sources.json.
A code is stored only when one of those sources publishes it.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.catalog import load_catalog, select_tracked_games, select_trending_and_tracked_games
from rbxlib.codes import extract_codes, merge_codes
from rbxlib.feeds import codes_from_feed
from rbxlib.http import Client, HttpError
from rbxlib.io import load_json, write_json_if_semantic_change
from rbxlib.runtime import repo_root_from, utc_now
from rbxlib.schema import validate_changelog, validate_codes_document
from rbxlib.primary_sources import run_primary_sources_scan
from rbxlib.updates import collect_game_rows


def tracked_games(catalog, sources, smoke: bool, root: Path | None = None):
    if smoke:
        games = select_tracked_games(
            catalog,
            include_curated=bool(sources.get("includeCurated", True)),
            extra_limit=0,
        )
        return [game for game in games if game.get("curated")][:2]

    extra = int(sources.get("extraGames", 50))
    monthly_top_games: list[dict] = []
    primary_index_games: list[dict] = []
    if root is not None:
        if sources.get("includeMonthlyTop", True):
            monthly_doc = load_json(root / "data" / "monthly-top.json", {})
            if isinstance(monthly_doc, dict) and isinstance(monthly_doc.get("games"), list):
                monthly_top_games = monthly_doc["games"]
        if int(sources.get("topPlayingLimit", 50)) > 0:
            ps_doc = load_json(root / "data" / "primary-sources-index.json", {})
            if isinstance(ps_doc, dict) and isinstance(ps_doc.get("games"), list):
                primary_index_games = ps_doc["games"]

    return select_trending_and_tracked_games(
        catalog,
        include_curated=bool(sources.get("includeCurated", True)),
        extra_limit=extra,
        monthly_top_games=monthly_top_games,
        primary_index_games=primary_index_games,
        top_playing_limit=int(sources.get("topPlayingLimit", 50)),
    )


def build_checked_games(
    existing_checked: dict | None,
    games: list[dict],
    codes: list[dict],
    checked_universe_ids: set[int],
    now: str,
) -> dict[str, str]:
    """Build deterministic slug -> ISO UTC last-checked map for verified games.

    Preserves previous timestamps for games not reached in this run and only
    updates games whose universeId actually returned live data this run.
    """
    result: dict[str, str] = {}
    if isinstance(existing_checked, dict):
        for slug, stamp in existing_checked.items():
            if isinstance(slug, str) and slug.strip() and isinstance(stamp, str) and stamp.strip():
                result[slug.strip().lower()] = stamp.strip()

    for game in games:
        uid = int(game.get("universeId") or 0)
        slug = str(game.get("slug") or "").strip().lower()
        if slug and uid in checked_universe_ids:
            result[slug] = now

    for record in codes:
        if not isinstance(record, dict):
            continue
        slug = str(record.get("gameSlug") or "").strip().lower()
        uid = int(record.get("universeId") or 0)
        if not slug:
            continue
        if uid in checked_universe_ids:
            result[slug] = now
        elif slug not in result and record.get("lastCheckedAt"):
            result[slug] = str(record["lastCheckedAt"])

    return dict(sorted(result.items()))


def codes_from_descriptions(games, rows):
    found = []
    checked = set()
    for game in games:
        row = rows.get(game["universeId"])
        if not row:
            continue
        checked.add(game["universeId"])
        place_id = row.get("rootPlaceId") or game["placeId"]
        source_url = f"https://www.roblox.com/games/{place_id}"
        for code in extract_codes(row.get("description") or ""):
            found.append(
                {
                    "gameSlug": game["slug"],
                    "gameName": game["name"],
                    "universeId": game["universeId"],
                    "code": code["code"],
                    "reward": code["reward"],
                    "status": code["status"],
                    "sourceUrl": source_url,
                    "official": True,
                }
            )
    return found, checked


def codes_from_feeds(client, feeds, games, on_error):
    found = []
    checked_universes = set()
    for feed in feeds:
        if not feed.get("enabled"):
            continue
        url = (feed.get("url") or "").strip()
        if not url:
            on_error(f"feed {feed.get('name') or 'unnamed'} is enabled but has no url; skipped")
            continue
        try:
            xml_text = client.get_text(url)
        except (HttpError, TimeoutError, OSError, ValueError) as exc:
            on_error(f"feed failed ({url}): {exc}")
            continue
        game_slug = (feed.get("gameSlug") or "").strip() or None
        items = codes_from_feed(xml_text, games, feed_url=url, game_slug=game_slug)
        found.extend(items)
        if game_slug:
            match = next((game for game in games if game["slug"] == game_slug), None)
            if match:
                checked_universes.add(match["universeId"])
        else:
            checked_universes.update(game["universeId"] for game in games)
        print(f"feed {url}: {len(items)} code mention(s)")
        client.pause_between()
    return found, checked_universes


def run(root: Path, smoke: bool) -> int:
    catalog = load_catalog(root / "config" / "games-catalog.json")
    sources = load_json(root / "config" / "codes-sources.json", {})
    games = tracked_games(catalog, sources, smoke, root=root)
    if not games:
        print("No games selected. Check config/codes-sources.json.")
        return 1

    pause = float(sources.get("requestPauseSeconds", 0.35))
    client = Client(pause=pause)
    print(f"Checking codes for {len(games)} priority game(s)")
    rows = collect_game_rows(
        client,
        [game["universeId"] for game in games],
        batch_size=int(sources.get("batchSize", 50)),
        on_error=print,
    )
    found, checked_ids = codes_from_descriptions(games, rows)
    feed_found, feed_universes = codes_from_feeds(
        client, sources.get("feeds") or [], games, on_error=print
    )
    found.extend(feed_found)

    data_dir = root / "data"
    primary_found: list[dict] = []
    primary_checked_ids: set[int] = set()
    if not smoke:
        try:
            ps_stats = run_primary_sources_scan(
                root,
                batch_size=50,
                max_groups=35,
                max_trello_boards=60,
                max_runtime_seconds=180.0,
                request_pause=0.2,
            )
            primary_found = list(ps_stats.get("autoPromotedFound") or [])
            primary_checked_ids = {int(uid) for uid in (ps_stats.get("checkedUniverseIds") or [])}
            print(
                f"primary_sources: games={ps_stats['gamesFetchedLive']}/{ps_stats['totalCatalogGames']} "
                f"batches={ps_stats['batchRequests']} groups={ps_stats['groupsCheckedThisRun']} "
                f"x={ps_stats['discoveredXHandles']} yt={ps_stats['discoveredYouTubeChannels']} "
                f"trello={ps_stats['discoveredTrelloBoards']} "
                f"auto_live={ps_stats.get('autoPromotedCount', 0)} "
                f"review={ps_stats.get('reviewCandidatesCount', ps_stats['newCandidatesSpotted'])} "
                f"elapsed={ps_stats['elapsedSeconds']}s"
            )
            if os.environ.get("GITHUB_ACTIONS") == "true":
                ps_files = [
                    str(data_dir / "primary-sources-index.json"),
                    str(data_dir / "primary-source-candidates.json"),
                ]
                existing_ps = [f for f in ps_files if Path(f).exists()]
                if existing_ps:
                    subprocess.run(["git", "add", "--", *existing_ps], cwd=root, check=False)
        except Exception as exc:
            print(f"primary_sources: non-fatal error skipped: {exc}")

    found.extend(primary_found)
    existing = load_json(data_dir / "codes.json", {"codes": []})
    all_checked_ids = checked_ids | feed_universes | primary_checked_ids
    if not all_checked_ids and not primary_found:
        print("No source responded. Leaving data/codes.json unchanged.")
        return 0

    now = utc_now()
    codes, changelog = merge_codes(
        existing.get("codes") or [],
        found,
        checked_universe_ids=checked_ids,
        checked_feed_urls=set(),
        checked_feed_universe_ids=feed_universes,
        now=now,
    )
    checked_games = build_checked_games(
        existing.get("checkedGames"),
        games,
        codes,
        all_checked_ids,
        now,
    )
    document = {"generatedAt": now, "checkedGames": checked_games, "codes": codes}
    change_document = {
        "generatedAt": now,
        "discovered": changelog["discovered"],
        "removed": changelog["removed"],
    }
    errors = validate_codes_document(document) + validate_changelog(change_document)
    if errors:
        print("Refusing to write invalid codes JSON:")
        for error in errors:
            print(f"  {error}")
        return 1

    wrote_codes = write_json_if_semantic_change(data_dir / "codes.json", document)
    wrote_changelog = write_json_if_semantic_change(
        data_dir / "codes-changelog.json", change_document
    )
    print(
        f"codes={len(codes)} discovered={len(changelog['discovered'])} "
        f"removed={len(changelog['removed'])} auto_live={len(primary_found)} "
        f"checked_games={len(checked_games)} live_priority={len(checked_ids)}/{len(games)} "
        f"wrote_codes={wrote_codes} wrote_changelog={wrote_changelog}"
    )

    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="Repository root")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Check only the first two curated games",
    )
    args = parser.parse_args(argv)
    root = args.root or repo_root_from(__file__)
    return run(root, args.smoke)


if __name__ == "__main__":
    sys.exit(main())
