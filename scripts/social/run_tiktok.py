#!/usr/bin/env python3
"""Render one 9:16 TikTok video and add it to the Buffer queue."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from buffer_client import (  # noqa: E402
    MAIN_ORG_ID,
    QUEUE_LIMIT,
    TIKTOK_CHANNEL_ID,
    BufferClient,
    metadata_for,
    video_asset,
)
import asset_guard  # noqa: E402
from captions import tiktok_caption  # noqa: E402
from games import (  # noqa: E402
    last_posted_at_from_tiktok_state,
    load_games,
    mark_tiktok_posted,
    posted_codes_from_tiktok_state,
    select_games,
)
from paths import TIKTOK_STATE  # noqa: E402
from runtime import (  # noqa: E402
    add_common_args,
    env_token,
    load_state,
    missing_secret_exit,
    save_state,
    utc_stamp,
)

COOLDOWN_DAYS = 7


def render_video(game: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(HERE / "render_tiktok.py"),
        "--out-dir",
        str(out_dir),
        "--game-slug",
        game["slug"],
        "--state-file",
        str(TIKTOK_STATE),
    ]
    subprocess.run(cmd, check=True)
    video = out_dir / "short.mp4"
    if not video.exists():
        raise RuntimeError(f"TikTok render did not produce {video}")
    meta_path = out_dir / "metadata.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        guard_msg = asset_guard.assert_asset_game_binding(
            meta,
            expected_slug=game["slug"],
            expected_universe_id=int(game["universeId"]) if game.get("universeId") else None,
        )
        print(f"[guard] TikTok pre-upload verified: {guard_msg}")
    return video


def run(args, *, client: BufferClient | None = None, games=None, renderer=None) -> dict:
    root = Path(args.root)
    state_path = root / "data" / "social-state" / "tiktok_posted_codes.json"
    if not state_path.exists():
        state_path = TIKTOK_STATE
    state = load_state(state_path, {"posts": []})
    catalog = games if games is not None else load_games(root, live=not args.offline)
    selected = select_games(
        catalog,
        posted_codes_from_tiktok_state(state),
        min_codes=3,
        require_new=True,
        cooldown_days=COOLDOWN_DAYS,
        last_posted=last_posted_at_from_tiktok_state(state),
        limit=1,
    )
    result = {"selected": [g["slug"] for g in selected], "posted": [], "skipped": [], "dryRun": bool(args.dry_run)}
    if not selected:
        print("No eligible game for TikTok.")
        return result

    game = selected[0]
    print(f"Selected {game['slug']} ({len(game['codes'])} codes)")
    token = env_token("BUFFER_API_KEY_MAIN")
    if not args.dry_run and not token and client is None:
        result["skipped"].append("missing BUFFER_API_KEY_MAIN")
        missing_secret_exit("BUFFER_API_KEY_MAIN")
        return result
    if client is None and not args.dry_run:
        client = BufferClient(token)

    if client is not None:
        free = client.free_slots(MAIN_ORG_ID, TIKTOK_CHANNEL_ID)
        print(f"TikTok free slots: {free}/{QUEUE_LIMIT}")
        if free <= 0:
            print("TikTok queue is full; skipping cleanly.")
            result["skipped"].append("queue full")
            return result

    out_dir = root / "output" / "social" / "tiktok" / game["slug"]
    video_path = out_dir / "short.mp4"
    renderer = renderer or render_video
    if not args.skip_render:
        video_path = renderer(game, out_dir)

    caption = tiktok_caption(game)
    if args.dry_run:
        result["posted"].append({"slug": game["slug"], "dryRun": True, "caption": caption})
        return result

    assert client is not None
    assets = []
    if not args.skip_render:
        asset = client.upload_file(video_path, MAIN_ORG_ID)
        assets = [video_asset(asset["id"])]
    post = client.create_post(
        channel_id=TIKTOK_CHANNEL_ID,
        text=caption,
        assets=assets,
        metadata=metadata_for("tiktok", game),
    )
    state = mark_tiktok_posted(state, game, utc_stamp(), post.get("id"))
    save_state(state_path, state)
    result["posted"].append({"slug": game["slug"], "id": post.get("id")})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Schedule one TikTok code video")
    add_common_args(parser)
    args = parser.parse_args(argv)
    if not args.dry_run and not env_token("BUFFER_API_KEY_MAIN"):
        return missing_secret_exit("BUFFER_API_KEY_MAIN")
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
