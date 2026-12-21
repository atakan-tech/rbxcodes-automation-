#!/usr/bin/env python3
"""Schedule Instagram Reels or a 4:5 feed post through Buffer."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from buffer_client import (  # noqa: E402
    IG_CHANNEL_ID,
    IG_ORG_ID,
    QUEUE_LIMIT,
    BufferClient,
    image_asset,
    metadata_for,
    video_asset,
)
import asset_guard  # noqa: E402
from captions import instagram_feed_caption, instagram_reel_caption  # noqa: E402
from games import (  # noqa: E402
    last_posted_at_from_instagram_state,
    load_games,
    mark_instagram_posted,
    posted_codes_from_instagram_state,
    select_games,
)
from paths import INSTAGRAM_STATE  # noqa: E402
from runtime import (  # noqa: E402
    add_common_args,
    env_token,
    load_state,
    missing_secret_exit,
    save_state,
    utc_stamp,
)

COOLDOWN_DAYS = 7


def slot_kind(now: datetime | None = None, override: str | None = None) -> str:
    if override in {"reel", "feed"}:
        return override
    stamp = now or datetime.now(timezone.utc)
    # 15:00 MEZ = 14:00 UTC is the feed-post slot. 10:00 and 20:00 MEZ are Reels.
    # Hours 14-15 UTC keep the feed slot if GitHub delays the scheduled run.
    if stamp.hour in {14, 15}:
        return "feed"
    return "reel"


def render_reel(game: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            str(HERE / "render_tiktok.py"),
            "--out-dir",
            str(out_dir),
            "--game-slug",
            game["slug"],
            "--state-file",
            str(INSTAGRAM_STATE),
        ],
        check=True,
    )
    video = out_dir / "short.mp4"
    if not video.exists():
        raise RuntimeError(f"Reel render did not produce {video}")
    meta_path = out_dir / "metadata.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        guard_msg = asset_guard.assert_asset_game_binding(
            meta,
            expected_slug=game["slug"],
            expected_universe_id=int(game["universeId"]) if game.get("universeId") else None,
        )
        print(f"[guard] Instagram Reel pre-upload verified: {guard_msg}")
    return video


def render_feed(games: list[dict], out_jpg: Path) -> Path:
    import make_feed_post

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    picked = []
    for game in games[:5]:
        picked.append(
            {
                "slug": game["slug"],
                "name": game["name"],
                "activeCount": game.get("activeCount") or len(game.get("codes") or []),
            }
        )
    make_feed_post.render(picked, out_jpg)
    return out_jpg


def run(args, *, client: BufferClient | None = None, games=None, reel_renderer=None, feed_renderer=None, now=None) -> dict:
    root = Path(args.root)
    state_path = root / "data" / "social-state" / "instagram_posted_codes.json"
    if not state_path.exists():
        state_path = INSTAGRAM_STATE
    state = load_state(state_path, {})
    catalog = games if games is not None else load_games(root, live=not args.offline)
    kind = slot_kind(now=now, override=getattr(args, "kind", None) or os.environ.get("SOCIAL_INSTAGRAM_KIND"))
    posted = posted_codes_from_instagram_state(state)
    last_posted = last_posted_at_from_instagram_state(state)
    selected = select_games(
        catalog,
        posted,
        min_codes=3,
        require_new=True,
        cooldown_days=COOLDOWN_DAYS,
        last_posted=last_posted,
        limit=5 if kind == "feed" else 1,
    )
    result = {
        "kind": kind,
        "selected": [g["slug"] for g in selected],
        "posted": [],
        "skipped": [],
        "dryRun": bool(args.dry_run),
    }
    if not selected:
        print("No eligible game for Instagram.")
        return result

    token = env_token("BUFFER_API_KEY_IG")
    if not args.dry_run and not token and client is None:
        result["skipped"].append("missing BUFFER_API_KEY_IG")
        missing_secret_exit("BUFFER_API_KEY_IG")
        return result
    if client is None and not args.dry_run:
        client = BufferClient(token)

    if client is not None:
        free = client.free_slots(IG_ORG_ID, IG_CHANNEL_ID)
        print(f"Instagram free slots: {free}/{QUEUE_LIMIT}")
        if free <= 0:
            print("Instagram queue is full; skipping cleanly.")
            result["skipped"].append("queue full")
            return result

    out_dir = root / "output" / "social" / "instagram"
    if kind == "feed":
        image_path = out_dir / "feed.jpg"
        if not args.skip_render:
            (feed_renderer or render_feed)(selected, image_path)
        caption = instagram_feed_caption(selected)
        print("Instagram slot: 4:5 feed post")
        if args.dry_run:
            result["posted"].append({"kind": "feed", "dryRun": True, "games": result["selected"]})
            return result
        assert client is not None
        assets = []
        if not args.skip_render:
            asset = client.upload_file(image_path, IG_ORG_ID)
            assets = [image_asset(asset["id"])]
        post = client.create_post(
            channel_id=IG_CHANNEL_ID,
            text=caption,
            assets=assets,
            metadata=metadata_for("instagram_feed"),
        )
        stamp = utc_stamp()
        for game in selected:
            state = mark_instagram_posted(state, game, stamp)
        save_state(state_path, state)
        result["posted"].append({"kind": "feed", "id": post.get("id")})
        return result

    game = selected[0]
    print(f"Instagram slot: Reel for {game['slug']}")
    video_path = out_dir / game["slug"] / "short.mp4"
    if not args.skip_render:
        video_path = (reel_renderer or render_reel)(game, out_dir / game["slug"])
    caption = instagram_reel_caption(game)
    if args.dry_run:
        result["posted"].append({"kind": "reel", "slug": game["slug"], "dryRun": True})
        return result
    assert client is not None
    assets = []
    if not args.skip_render:
        asset = client.upload_file(video_path, IG_ORG_ID)
        assets = [video_asset(asset["id"])]
    post = client.create_post(
        channel_id=IG_CHANNEL_ID,
        text=caption,
        assets=assets,
        metadata=metadata_for("instagram_reel"),
    )
    state = mark_instagram_posted(state, game, utc_stamp())
    save_state(state_path, state)
    result["posted"].append({"kind": "reel", "slug": game["slug"], "id": post.get("id")})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Schedule Instagram Reels or feed posts")
    add_common_args(parser)
    parser.add_argument("--kind", choices=["reel", "feed"], default=None)
    args = parser.parse_args(argv)
    if not args.dry_run and not env_token("BUFFER_API_KEY_IG"):
        return missing_secret_exit("BUFFER_API_KEY_IG")
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
