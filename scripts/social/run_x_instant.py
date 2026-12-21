"""Publish instant X posts when scanners or candidate-review promote a NEW code.

Uses the exact same Buffer thread path, Selina's 10 templates, strict single-game
binding, and shared state (data/social-state/x_posted_codes.json) as
run_x_pinterest.py, plus hourly/daily anti-spam caps so instant posts and the
10 scheduled posts never flood X.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from buffer_client import (
    BufferClient,
    BufferError,
    MAIN_ORG_ID,
    QUEUE_LIMIT,
    X_CHANNEL_ID,
    image_asset,
    metadata_for,
)
from captions import x_caption_with_meta, x_reply_caption
from games import (
    load_catalog,
    load_games,
    mark_x_posted,
    parse_time,
    posted_codes_from_x_state,
    utc_now,
)
from run_x_pinterest import render_thumbnail
from runtime import add_common_args, env_token, load_state, missing_secret_exit, save_state
from site_slugs import canonical_slug, fix_url

MAX_INSTANT_PER_HOUR = 2
MAX_INSTANT_PER_DAY = 6
MAX_PER_RUN = 2
MAX_TEXT_HASHES = 200
DEFAULT_MAX_AGE_HOURS = 2.0


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def _recent_timestamps(raw: list | None, now: datetime, window: timedelta) -> list[datetime]:
    cutoff = now - window
    stamps: list[datetime] = []
    for item in raw or []:
        ts = parse_time(str(item))
        if ts and ts >= cutoff:
            stamps.append(ts)
    return stamps


def load_recent_discoveries(
    root: Path,
    *,
    now: datetime | None = None,
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
    include_live: bool = False,
    fetcher=None,
) -> list[tuple[dict, dict]]:
    """Return list of (game_dict, code_item_dict) for newly promoted active codes."""
    now = now or utc_now()
    cutoff = now - timedelta(hours=max_age_hours)
    catalog = load_catalog(root)
    games_by_slug: dict[str, dict] = {}
    for g in load_games(root, live=include_live, fetcher=fetcher):
        games_by_slug[g["slug"]] = g

    candidates: list[tuple[datetime, dict, dict]] = []
    seen_keys: set[tuple[str, str]] = set()

    # 1) Primary source: data/codes-changelog.json -> discovered
    changelog_path = root / "data" / "codes-changelog.json"
    if changelog_path.exists():
        try:
            changelog = json.loads(changelog_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            changelog = {}
        for row in changelog.get("discovered") or []:
            if str(row.get("status") or "active") != "active":
                continue
            slug = str(row.get("gameSlug") or "").strip()
            code = str(row.get("code") or "").strip()
            if not slug or not code:
                continue
            ts = parse_time(row.get("firstSeenAt") or row.get("addedAt") or changelog.get("generatedAt"))
            if not ts or ts < cutoff:
                continue
            key = (slug, code.upper())
            if key in seen_keys:
                continue
            seen_keys.add(key)

            game = games_by_slug.get(slug)
            if not game:
                cat = catalog.get(slug, {})
                game = {
                    "slug": slug,
                    "name": row.get("gameName") or cat.get("name") or slug.replace("-", " ").title(),
                    "universeId": row.get("universeId") or cat.get("universeId"),
                    "placeId": cat.get("placeId"),
                    "codes": [{"code": code, "reward": str(row.get("reward") or "").strip(), "addedAt": ts.isoformat()}],
                    "activeCount": 1,
                    "url": "https://rbxcodes.online/codes/" + canonical_slug(slug, row.get("gameName") or cat.get("name")),
                }
            code_item = {"code": code, "reward": str(row.get("reward") or "").strip(), "addedAt": ts.isoformat()}
            candidates.append((ts, game, code_item))

    # 2) Optional live feed scan (catches codes promoted by scanner-*.yml directly to worker.js)
    if include_live:
        for slug, game in games_by_slug.items():
            for item in game.get("codes") or []:
                code = str(item.get("code") or "").strip()
                ts = parse_time(item.get("addedAt"))
                if not code or not ts or ts < cutoff:
                    continue
                key = (slug, code.upper())
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                candidates.append((ts, game, item))

    # Newest first
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [(g, c) for _, g, c in candidates]


def run(
    args,
    *,
    client: BufferClient | None = None,
    fetcher=None,
    renderer=None,
    now: datetime | None = None,
) -> dict:
    now = now or utc_now()
    root = Path(args.root)
    state_path = root / "data" / "social-state" / "x_posted_codes.json"
    state = load_state(state_path, {})
    posted = posted_codes_from_x_state(state)
    seen_hashes: list[str] = list(state.get("_text_hashes") or [])
    seen_hash_set = set(seen_hashes)
    last_tpl = state.get("_last_x_template")
    if not isinstance(last_tpl, int):
        last_tpl = None

    raw_ts = list(state.get("_instant_post_timestamps") or [])
    last_hour = _recent_timestamps(raw_ts, now, timedelta(hours=1))
    last_day = _recent_timestamps(raw_ts, now, timedelta(hours=24))
    hour_remaining = max(0, MAX_INSTANT_PER_HOUR - len(last_hour))
    day_remaining = max(0, MAX_INSTANT_PER_DAY - len(last_day))
    cap = min(MAX_PER_RUN, hour_remaining, day_remaining)

    result = {"candidates": 0, "posted": [], "skipped": []}
    if cap <= 0:
        msg = f"Instant X cap reached (hour={len(last_hour)}/{MAX_INSTANT_PER_HOUR}, day={len(last_day)}/{MAX_INSTANT_PER_DAY})."
        print(msg)
        result["skipped"].append(msg)
        return result

    discoveries = load_recent_discoveries(
        root,
        now=now,
        max_age_hours=float(getattr(args, "max_age_hours", DEFAULT_MAX_AGE_HOURS)),
        include_live=bool(getattr(args, "include_live", False)) and not args.offline,
        fetcher=fetcher,
    )

    # Filter out already-posted codes and keep at most 1 instant post per game per run
    eligible: list[tuple[dict, dict]] = []
    seen_slugs: set[str] = set()
    for game, code_item in discoveries:
        slug = game["slug"]
        if slug in seen_slugs:
            continue
        posted_upper = {c.upper() for c in posted.get(slug, set())}
        if code_item["code"].upper() in posted_upper:
            continue
        seen_slugs.add(slug)
        eligible.append((game, code_item))

    result["candidates"] = len(eligible)
    if not eligible:
        print("No new unposted codes eligible for instant X post.")
        return result

    token = env_token("BUFFER_API_KEY_MAIN")
    if not args.dry_run and not token and client is None:
        result["skipped"].append("missing BUFFER_API_KEY_MAIN")
        missing_secret_exit("BUFFER_API_KEY_MAIN")
        return result

    if client is None and not args.dry_run:
        client = BufferClient(token)

    x_free = QUEUE_LIMIT
    if client is not None:
        x_free = client.free_slots(MAIN_ORG_ID, X_CHANNEL_ID)
        if x_free <= 0:
            print("X queue is full; skipping instant post cleanly.")
            result["skipped"].append("x queue full")
            return result

    budget = min(cap, x_free)
    renderer = renderer or render_thumbnail
    out_dir = root / "output" / "social" / "x-instant"
    posted_any = False

    for game, code_item in eligible[:budget]:
        x_text, tpl_idx, chosen_code = x_caption_with_meta(
            game,
            now=now,
            last_template_index=last_tpl,
            code_item=code_item,
        )
        x_reply = x_reply_caption(game)
        x_h = _text_hash(x_text)
        if x_h in seen_hash_set:
            print(f"Instant X skipped for {game['slug']} ({chosen_code}): duplicate text hash.")
            continue

        image_path = out_dir / f"{game['slug']}.jpg"
        has_image = not args.skip_render and bool(game.get("universeId"))
        if has_image:
            renderer(game, image_path)

        print(f"Instant X selected {game['slug']} code={chosen_code} tpl=#{tpl_idx + 1}")
        if args.dry_run:
            result["posted"].append(
                {
                    "slug": game["slug"],
                    "code": chosen_code,
                    "dryRun": True,
                    "xTemplate": tpl_idx + 1,
                    "xText": x_text,
                    "xReply": x_reply,
                }
            )
            last_tpl = tpl_idx
            continue

        assert client is not None
        assets = []
        if has_image:
            asset = client.upload_file(image_path, MAIN_ORG_ID)
            assets = [image_asset(asset["id"])]

        try:
            post = client.create_post(
                channel_id=X_CHANNEL_ID,
                text=x_text,
                assets=assets,
                metadata=metadata_for("x", game, root_text=x_text, reply_text=x_reply, assets=assets),
                mode="shareNow",
            )
        except BufferError as exc:
            print(f"Instant X post skipped for {game['slug']}: {exc}")
            result["skipped"].append(f"{game['slug']}: {exc}")
            continue

        # Mark only the posted code + game state so scheduled runs don't repost it
        game_for_state = dict(game)
        game_for_state["codes"] = [code_item]
        state = mark_x_posted(state, game_for_state)
        seen_hashes.append(x_h)
        seen_hash_set.add(x_h)
        last_tpl = tpl_idx
        last_day.append(now)
        state["_text_hashes"] = seen_hashes[-MAX_TEXT_HASHES:]
        state["_last_x_template"] = last_tpl
        state["_instant_post_timestamps"] = [ts.isoformat() for ts in last_day[-20:]]
        posted_any = True
        result["posted"].append({"slug": game["slug"], "code": chosen_code, "id": post.get("id")})

    if posted_any and not args.dry_run:
        save_state(state_path, state)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish instant X posts for newly promoted Roblox codes")
    add_common_args(parser)
    parser.add_argument(
        "--include-live",
        action="store_true",
        help="Also inspect live site codes feed for newly added codes",
    )
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=DEFAULT_MAX_AGE_HOURS,
        help="Only instant-post codes discovered within this many hours",
    )
    args = parser.parse_args(argv)
    if not args.dry_run and not env_token("BUFFER_API_KEY_MAIN"):
        return missing_secret_exit("BUFFER_API_KEY_MAIN")
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
