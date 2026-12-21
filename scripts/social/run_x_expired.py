"""Daily 'Expired codes of the day' X post (strictly 1 game per post, link in self-reply)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta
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
from captions import x_expired_caption, x_expired_reply_caption
from games import load_catalog, load_games, parse_time, utc_now
from run_x_pinterest import render_thumbnail
from runtime import add_common_args, env_token, load_state, missing_secret_exit, save_state
from site_slugs import canonical_slug, fix_url


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def pick_expired_game(
    root: Path,
    posted_state: dict,
    *,
    now: datetime | None = None,
    live: bool = True,
    fetcher=None,
) -> tuple[dict, list[str]] | None:
    """Pick 1 game with recently expired codes that hasn't been posted yet."""
    now = now or utc_now()
    recent_cutoff = now - timedelta(hours=48)
    catalog = load_catalog(root)
    active_by_slug = {g["slug"]: g for g in load_games(root, live=live, fetcher=fetcher)}
    already = {
        slug: {str(c).upper() for c in vals}
        for slug, vals in (posted_state.get("games") or {}).items()
        if isinstance(vals, list)
    }

    buckets: dict[str, list[tuple[int, str]]] = {}

    def add_code(slug: str, code: str, priority: int) -> None:
        slug = str(slug or "").strip()
        code = str(code or "").strip()
        if not slug or not code:
            return
        if code.upper() in already.get(slug, set()):
            return
        existing = {c.upper() for _, c in buckets.get(slug, [])}
        if code.upper() not in existing:
            buckets.setdefault(slug, []).append((priority, code))

    # 1) Changelog removed codes (highest priority = expired right now)
    changelog_path = root / "data" / "codes-changelog.json"
    if changelog_path.exists():
        try:
            chg = json.loads(changelog_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            chg = {}
        for row in chg.get("removed") or []:
            add_code(row.get("gameSlug") or "", row.get("code") or "", 3)

    # 2) data/codes.json expired codes checked recently
    codes_path = root / "data" / "codes.json"
    if codes_path.exists():
        try:
            cd = json.loads(codes_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cd = {}
        for row in cd.get("codes") or []:
            if row.get("status") != "expired":
                continue
            ts = parse_time(row.get("lastCheckedAt") or row.get("firstSeenAt"))
            prio = 2 if (ts and ts >= recent_cutoff) else 1
            add_code(row.get("gameSlug") or "", row.get("code") or "", prio)

    # 3) data/expired-codes.json (curated expired codes archive)
    exp_path = root / "data" / "expired-codes.json"
    if exp_path.exists():
        try:
            exp_data = json.loads(exp_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            exp_data = {}
        for slug, items in (exp_data.get("games") or {}).items():
            for item in items or []:
                if str(item.get("status") or "expired") != "expired":
                    continue
                add_code(slug, item.get("code") or "", 1)

    if not buckets:
        return None

    # Rank games: highest priority expired codes first, prefer games with active codes on site,
    # and prefer games with at least 2 expired codes to make a useful roundup.
    def game_rank(item: tuple[str, list[tuple[int, str]]]) -> tuple[int, int, int, int]:
        slug, entries = item
        max_prio = max(p for p, _ in entries)
        has_active = 1 if slug in active_by_slug else 0
        at_least_two = 1 if len(entries) >= 2 else 0
        active_cnt = int((active_by_slug.get(slug) or {}).get("activeCount") or 0)
        return (max_prio, has_active, at_least_two, min(active_cnt, 50))

    best_slug, best_entries = max(buckets.items(), key=game_rank)
    best_entries.sort(key=lambda pair: (-pair[0], pair[1]))
    chosen_codes = [c for _, c in best_entries[:4]]

    game = active_by_slug.get(best_slug)
    if not game:
        cat = catalog.get(best_slug, {})
        game = {
            "slug": best_slug,
            "name": cat.get("name") or best_slug.replace("-", " ").title(),
            "universeId": cat.get("universeId"),
            "placeId": cat.get("placeId"),
            "codes": [{"code": c, "reward": ""} for c in chosen_codes],
            "activeCount": 0,
            "url": "https://rbxcodes.online/codes/" + canonical_slug(best_slug, cat.get("name")),
        }
    return game, chosen_codes


def run(args, *, client: BufferClient | None = None, fetcher=None, renderer=None, now: datetime | None = None) -> dict:
    now = now or utc_now()
    root = Path(args.root)
    state_path = root / "data" / "social-state" / "x_expired_posted.json"
    state = load_state(state_path, {"games": {}, "_text_hashes": [], "lastDate": ""})
    today = now.strftime("%Y-%m-%d")
    result = {"selected": None, "posted": [], "skipped": []}

    if not args.dry_run and state.get("lastDate") == today and not getattr(args, "force", False):
        print(f"Expired codes post already sent for {today}; skipping.")
        result["skipped"].append(f"already posted for {today}")
        return result

    picked = pick_expired_game(root, state, now=now, live=not args.offline, fetcher=fetcher)
    if not picked:
        print("No unposted expired codes available.")
        result["skipped"].append("no expired codes")
        return result

    game, expired_codes = picked
    result["selected"] = {"slug": game["slug"], "expiredCodes": expired_codes}
    x_text = x_expired_caption(game, expired_codes)
    x_reply = x_expired_reply_caption(game)
    x_h = _text_hash(x_text)
    seen_hashes = list(state.get("_text_hashes") or [])
    if x_h in set(seen_hashes):
        print(f"Expired post skipped for {game['slug']}: duplicate text hash.")
        result["skipped"].append("duplicate hash")
        return result

    out_dir = root / "output" / "social" / "x-expired"
    image_path = out_dir / f"{game['slug']}.jpg"
    renderer = renderer or render_thumbnail
    has_image = not args.skip_render and bool(game.get("universeId"))
    if has_image:
        renderer(game, image_path)

    print(f"Selected expired roundup for {game['slug']}: {', '.join(expired_codes)}")
    if args.dry_run:
        result["posted"].append(
            {
                "slug": game["slug"],
                "expiredCodes": expired_codes,
                "dryRun": True,
                "xText": x_text,
                "xReply": x_reply,
            }
        )
        return result

    token = env_token("BUFFER_API_KEY_MAIN")
    if not token and client is None:
        result["skipped"].append("missing BUFFER_API_KEY_MAIN")
        missing_secret_exit("BUFFER_API_KEY_MAIN")
        return result

    client = client or BufferClient(token)
    if client.free_slots(MAIN_ORG_ID, X_CHANNEL_ID) <= 0:
        print("X queue is full; skipping expired codes post.")
        result["skipped"].append("x queue full")
        return result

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
        print(f"Expired X post skipped for {game['slug']}: {exc}")
        result["skipped"].append(str(exc))
        return result

    games_map = dict(state.get("games") or {})
    prev = list(games_map.get(game["slug"]) or [])
    games_map[game["slug"]] = list(dict.fromkeys(prev + expired_codes))
    state["games"] = games_map
    seen_hashes.append(x_h)
    state["_text_hashes"] = seen_hashes[-200:]
    state["lastDate"] = today
    save_state(state_path, state)
    result["posted"].append({"slug": game["slug"], "id": post.get("id"), "expiredCodes": expired_codes})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish daily Expired codes of the day X post")
    add_common_args(parser)
    parser.add_argument("--force", action="store_true", help="Ignore once-per-day guard")
    args = parser.parse_args(argv)
    if not args.dry_run and not env_token("BUFFER_API_KEY_MAIN"):
        return missing_secret_exit("BUFFER_API_KEY_MAIN")
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
