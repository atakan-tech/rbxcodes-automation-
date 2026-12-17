#!/usr/bin/env python3
"""Snapshot Roblox visit counts and build the monthly Top list.

The ranking uses 30-day visit growth when that history exists, the newest
real delta when the archive is shorter, and total visits when a game has
only one snapshot. Concurrent player counts are not collected or written.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.catalog import load_catalog, select_tracked_games
from rbxlib.http import Client
from rbxlib.io import load_json, write_json, write_json_if_semantic_change
from rbxlib.ranking import append_snapshot, build_monthly_top, prune_snapshots
from rbxlib.runtime import load_site, repo_root_from, utc_now, utc_today
from rbxlib.schema import validate_monthly_top
from rbxlib.updates import collect_game_rows, collect_icons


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


def run(root: Path, smoke: bool) -> int:
    catalog = load_catalog(root / "config" / "games-catalog.json")
    tracking = load_json(root / "config" / "tracking.json", {})
    section = tracking.get("monthlyRanking") or {}
    site = load_site(root)
    games = select_games(catalog, section, smoke)
    if not games:
        print("No games selected. Check config/tracking.json.")
        return 1

    batch_size = int(section.get("batchSize", 50))
    client = Client(pause=float(section.get("requestPauseSeconds", 0.35)))
    print(f"Snapshotting visits for {len(games)} game(s)")
    rows = collect_game_rows(
        client,
        [game["universeId"] for game in games],
        batch_size=batch_size,
        on_error=print,
    )
    if not rows:
        print("Roblox returned no game payloads. Leaving ranking files unchanged.")
        return 0

    visits = {}
    for universe_id, row in rows.items():
        if row.get("visits") is None:
            continue
        visits[int(universe_id)] = int(row["visits"])
    icons = collect_icons(client, list(visits), batch_size=batch_size, on_error=print)

    today = utc_today()
    data_dir = root / "data"
    existing = load_json(data_dir / "snapshots.json", {"snapshots": []})
    snapshots = prune_snapshots(
        existing.get("snapshots") or [],
        today=today,
        retention_days=int(section.get("snapshotRetentionDays", 45)),
    )
    snapshots = append_snapshot(snapshots, today, visits)
    snapshots = prune_snapshots(
        snapshots,
        today=today,
        retention_days=int(section.get("snapshotRetentionDays", 45)),
    )

    generated_at = utc_now()
    document = build_monthly_top(
        snapshots,
        [game for game in games if game["universeId"] in visits],
        icons=icons,
        site_base=site["siteBaseUrl"],
        game_path=site["gamePathTemplate"],
        window_days=int(section.get("growthWindowDays", 30)),
        top_n=int(section.get("topN", 50)),
        generated_at=generated_at,
    )
    errors = validate_monthly_top(document)
    if errors:
        print("Refusing to write invalid monthly-top JSON:")
        for error in errors:
            print(f"  {error}")
        return 1

    wrote_snapshots = write_json(data_dir / "snapshots.json", {"snapshots": snapshots})
    wrote_top = write_json_if_semantic_change(data_dir / "monthly-top.json", document)
    print(
        f"snapshots={len(snapshots)} ranked={len(document['games'])} "
        f"basis={document['basis']} historyDays={document['historyDays']} "
        f"wrote_snapshots={wrote_snapshots} wrote_top={wrote_top}"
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
