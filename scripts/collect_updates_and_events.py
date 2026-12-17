#!/usr/bin/env python3
"""Collect game updates and upcoming/live Roblox virtual events.

Writes data/updates.json and data/live-events.json for the
rbxcodes.online news page. One failing universe is skipped.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.catalog import load_catalog, select_tracked_games
from rbxlib.events import fetch_virtual_events, merge_event_lists, parse_virtual_events
from rbxlib.http import Client
from rbxlib.io import load_json, write_json_if_semantic_change
from rbxlib.runtime import load_site, repo_root_from, utc_now
from rbxlib.schema import validate_live_events, validate_updates
from rbxlib.updates import build_update_feed, collect_game_rows, collect_icons


def select_games(catalog, section, smoke: bool):
    extra = 0 if smoke else int(section.get("extraGames", 0))
    games = select_tracked_games(
        catalog,
        include_curated=bool(section.get("includeCurated", True)),
        extra_limit=extra,
    )
    if smoke:
        games = [game for game in games if game.get("curated")][:2]
    return games


def collect_events(client, games, site, now, on_error):
    fresh = {}
    fetched = set()
    for game in games:
        payload = fetch_virtual_events(client, game["universeId"], on_error=on_error)
        client.pause_between()
        if payload is None:
            continue
        fetched.add(game["universeId"])
        fresh[game["universeId"]] = parse_virtual_events(
            payload,
            game=game,
            now=now,
            site_base=site["siteBaseUrl"],
            game_path=site["gamePathTemplate"],
        )
    return fresh, fetched


def run(root: Path, smoke: bool) -> int:
    catalog = load_catalog(root / "config" / "games-catalog.json")
    tracking = load_json(root / "config" / "tracking.json", {})
    section = tracking.get("updatesAndEvents") or {}
    site = load_site(root)
    games = select_games(catalog, section, smoke)
    if not games:
        print("No games selected. Check config/tracking.json.")
        return 1

    catalog_by_id = {game["universeId"]: game for game in games}
    universe_ids = [game["universeId"] for game in games]
    batch_size = int(section.get("batchSize", 50))
    client = Client(pause=float(section.get("requestPauseSeconds", 0.35)))
    print(f"Collecting updates and events for {len(games)} game(s)")

    rows = collect_game_rows(client, universe_ids, batch_size=batch_size, on_error=print)
    icons = collect_icons(client, list(rows), batch_size=batch_size, on_error=print)
    now = datetime.now(timezone.utc)
    fresh_events, fetched_event_ids = collect_events(client, games, site, now, print)

    data_dir = root / "data"
    previous_updates = load_json(data_dir / "updates.json", {"updates": []}).get("updates") or []
    previous_events = load_json(data_dir / "live-events.json", {"events": []}).get("events") or []

    if not rows and not fetched_event_ids:
        print("Roblox returned no game or event payloads. Leaving data files unchanged.")
        return 0

    generated_at = utc_now()
    updates = build_update_feed(
        previous_updates,
        rows,
        catalog_by_id,
        icons,
        site_base=site["siteBaseUrl"],
        game_path=site["gamePathTemplate"],
        fetched_ids=set(rows),
        max_items=int(section.get("maxUpdates", 120)),
    )
    events = merge_event_lists(previous_events, fresh_events, fetched_event_ids)
    updates_document = {"generatedAt": generated_at, "updates": updates}
    events_document = {"generatedAt": generated_at, "events": events}
    errors = validate_updates(updates_document) + validate_live_events(events_document)
    if errors:
        print("Refusing to write invalid updates/events JSON:")
        for error in errors:
            print(f"  {error}")
        return 1

    wrote_updates = False
    wrote_events = False
    if rows:
        wrote_updates = write_json_if_semantic_change(data_dir / "updates.json", updates_document)
    if fetched_event_ids or not previous_events:
        wrote_events = write_json_if_semantic_change(data_dir / "live-events.json", events_document)
    print(
        f"updates={len(updates)} events={len(events)} "
        f"games_fetched={len(rows)} event_universes={len(fetched_event_ids)} "
        f"wrote_updates={wrote_updates} wrote_events={wrote_events}"
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="Repository root")
    parser.add_argument("--smoke", action="store_true", help="Only the first two curated games")
    args = parser.parse_args(argv)
    root = args.root or repo_root_from(__file__)
    return run(root, args.smoke)


if __name__ == "__main__":
    sys.exit(main())
