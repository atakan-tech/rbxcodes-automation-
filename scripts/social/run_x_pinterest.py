"""Publish X and Pinterest code posts through Buffer (1 game per run, 10x/day)."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from buffer_client import (
    BufferClient,
    BufferError,
    MAIN_ORG_ID,
    PINTEREST_CHANNEL_ID,
    QUEUE_LIMIT,
    X_CHANNEL_ID,
    image_asset,
    metadata_for,
)
from captions import pinterest_caption, pinterest_title, x_caption_with_meta, x_reply_caption
from games import load_games, mark_x_posted, posted_codes_from_x_state, select_games
from runtime import add_common_args, env_token, load_state, missing_secret_exit, save_state

MAX_POSTS = 1
MAX_TEXT_HASHES = 200


def render_thumbnail(game: dict, out_jpg: Path) -> Path:
    import thumbnail as thumb_mod

    if not game.get("universeId"):
        raise ValueError(f"Refusing to render thumbnail without universeId for {game.get('slug')}")
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    thumb_mod.generate_thumbnail(
        game_name=game["name"],
        out_jpg=out_jpg,
        universe_id=int(game["universeId"]),
        best_code=(game.get("codes") or [{"code": "NEWCODE"}])[0]["code"],
    )
    return out_jpg


def _has_valid_universe_id(game: dict) -> bool:
    try:
        return int(game.get("universeId") or 0) > 0
    except (TypeError, ValueError):
        return False


def filter_games_with_universe_id(games: list[dict]) -> list[dict]:
    """Drop games without a usable universeId so one bad entry cannot crash the run."""
    valid = []
    for g in games:
        if _has_valid_universe_id(g):
            valid.append(g)
        else:
            print(f"Skipping {g.get('slug') or g.get('name') or '?'}: missing or invalid universeId.")
    return valid


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def run(args, *, client: BufferClient | None = None, games: list[dict] | None = None, fetcher=None, renderer=None) -> dict:
    state_path = Path(args.root) / "data" / "social-state" / "x_posted_codes.json"
    state = load_state(state_path, {})
    posted = posted_codes_from_x_state(state)
    seen_hashes: list[str] = list(state.get("_text_hashes") or [])
    seen_hash_set = set(seen_hashes)
    last_tpl = state.get("_last_x_template")
    if not isinstance(last_tpl, int):
        last_tpl = None

    games = games if games is not None else load_games(Path(args.root), live=not args.offline, fetcher=fetcher)
    games = filter_games_with_universe_id(games)
    selected = select_games(games, posted, min_codes=3, require_new=True, limit=MAX_POSTS)
    result = {"dryRun": bool(args.dry_run), "selected": [g["slug"] for g in selected], "posted": [], "skipped": []}

    if not selected:
        print("No eligible games for X/Pinterest.")
        return result

    token = env_token("BUFFER_API_KEY_MAIN")
    if not args.dry_run and not token and client is None:
        result["skipped"].append("missing BUFFER_API_KEY_MAIN")
        missing_secret_exit("BUFFER_API_KEY_MAIN")
        return result

    if client is None and not args.dry_run:
        client = BufferClient(token)

    x_free = QUEUE_LIMIT
    pin_free = QUEUE_LIMIT
    if client is not None:
        x_free = client.free_slots(MAIN_ORG_ID, X_CHANNEL_ID)
        pin_free = client.free_slots(MAIN_ORG_ID, PINTEREST_CHANNEL_ID)
        print(f"X free slots: {x_free}/{QUEUE_LIMIT}; Pinterest free slots: {pin_free}/{QUEUE_LIMIT}")
        if x_free <= 0 and pin_free <= 0:
            print("X and Pinterest queues are full; skipping cleanly.")
            result["skipped"].append("queues full")
            return result

    budget = min(MAX_POSTS, max(x_free, pin_free) if client is not None else MAX_POSTS)
    renderer = renderer or render_thumbnail
    out_dir = Path(args.root) / "output" / "social" / "x-pinterest"
    posted_any = False

    for game in selected[:budget]:
        image_path = out_dir / f"{game['slug']}.jpg"
        if not args.skip_render:
            renderer(game, image_path)
        x_text, tpl_idx, chosen_code = x_caption_with_meta(game, last_template_index=last_tpl)
        x_reply = x_reply_caption(game)
        pin_text = pinterest_caption(game)
        pin_title = pinterest_title(game)
        x_h = _text_hash(x_text)
        pin_h = _text_hash(pin_text)
        print(
            f"Selected {game['slug']} ({len(game['codes'])} codes, "
            f"{len(game.get('newCodes') or [])} new, X tpl #{tpl_idx + 1}, code={chosen_code})"
        )

        if args.dry_run:
            result["posted"].append(
                {
                    "slug": game["slug"],
                    "dryRun": True,
                    "xTemplate": tpl_idx + 1,
                    "xCode": chosen_code,
                    "xText": x_text,
                    "xReply": x_reply,
                }
            )
            last_tpl = tpl_idx
            continue

        assert client is not None
        asset_id = None
        if not args.skip_render:
            asset = client.upload_file(image_path, MAIN_ORG_ID)
            asset_id = asset["id"]
        assets = [image_asset(asset_id)] if asset_id else []

        posted_channels = []
        if x_free > 0 and x_h not in seen_hash_set:
            try:
                post = client.create_post(
                    channel_id=X_CHANNEL_ID,
                    text=x_text,
                    assets=assets,
                    metadata=metadata_for("x", game, root_text=x_text, reply_text=x_reply, assets=assets),
                    mode="shareNow",
                )
                posted_channels.append({"channel": "x", "id": post.get("id"), "threaded": True})
                seen_hashes.append(x_h)
                seen_hash_set.add(x_h)
                last_tpl = tpl_idx
                x_free -= 1
            except BufferError as exc:
                print(f"X post skipped for {game['slug']}: {exc}")
        elif x_h in seen_hash_set:
            print(f"X post skipped for {game['slug']}: duplicate caption text hash.")
        else:
            print("X queue is full; skipping X for this game.")

        if pin_free > 0 and pin_h not in seen_hash_set:
            try:
                post = client.create_post(
                    channel_id=PINTEREST_CHANNEL_ID,
                    text=pin_text,
                    assets=assets,
                    metadata=metadata_for("pinterest", game, title=pin_title, url=game.get("url")),
                    mode="shareNow",
                )
                posted_channels.append({"channel": "pinterest", "id": post.get("id")})
                seen_hashes.append(pin_h)
                seen_hash_set.add(pin_h)
                pin_free -= 1
            except BufferError as exc:
                print(f"Pinterest post skipped for {game['slug']}: {exc}")
        elif pin_h in seen_hash_set:
            print(f"Pinterest post skipped for {game['slug']}: duplicate caption text hash.")
        else:
            print("Pinterest queue is full; skipping Pinterest for this game.")

        if posted_channels:
            state = mark_x_posted(state, game)
            state["_text_hashes"] = seen_hashes[-MAX_TEXT_HASHES:]
            if last_tpl is not None:
                state["_last_x_template"] = last_tpl
            posted_any = True
            result["posted"].append({"slug": game["slug"], "channels": posted_channels})

    if posted_any and not args.dry_run:
        save_state(state_path, state)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish X and Pinterest code posts")
    add_common_args(parser)
    args = parser.parse_args(argv)
    if not args.dry_run and not env_token("BUFFER_API_KEY_MAIN"):
        return missing_secret_exit("BUFFER_API_KEY_MAIN")
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
