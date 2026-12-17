"""Game-update feed built from Roblox's public games API."""

from __future__ import annotations

import re

from rbxlib.http import HttpError, chunked
from rbxlib.urls import game_urls

HEADING_RE = re.compile(
    r"(?i)^(?:update|updates|changelog|patch notes|what's new|whats new)\s*:?\s*$"
)
INLINE_RE = re.compile(
    r"(?i)^(update|updates|changelog|patch notes|what's new|whats new)\s*:\s*(.*)$"
)


def _trim(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    clipped = text[:limit].rsplit("\n", 1)[0].rsplit(" ", 1)[0].strip()
    return clipped or text[:limit].strip()


def summarize_description(description: str | None, limit: int = 600) -> str:
    """Return update text that is actually in the description.

    A heading such as "Update:" or "Changelog" keeps only the following
    block. Otherwise the description excerpt itself is used. No highlight
    is written that the developer did not publish.
    """
    if not description:
        return ""
    lines = str(description).splitlines()
    for index, raw in enumerate(lines):
        stripped = raw.strip()
        inline = INLINE_RE.match(stripped)
        if HEADING_RE.match(stripped) or (inline and not inline.group(2).strip()):
            chunk = []
            for follow in lines[index + 1 :]:
                if not follow.strip():
                    if chunk:
                        break
                    continue
                chunk.append(follow.strip())
            text = "\n".join(chunk).strip()
            if text:
                return _trim(text, limit)
        if inline and inline.group(2).strip():
            return _trim(inline.group(2).strip(), limit)
    excerpt = "\n".join(line.strip() for line in lines if line.strip())
    return _trim(excerpt, limit)


def _entry_from_row(game, row, icon, site_base, game_path, previous_updated, summary):
    place_id = int(row.get("rootPlaceId") or game["placeId"])
    linked = dict(game)
    linked["placeId"] = place_id
    urls = game_urls(linked, site_base, game_path)
    return {
        "universeId": int(game["universeId"]),
        "placeId": place_id,
        "slug": game["slug"],
        "name": game["name"],
        "updatedAt": row.get("updated") or "",
        "previousUpdatedAt": previous_updated,
        "summary": summary,
        "iconUrl": icon or "",
        "robloxUrl": urls["robloxUrl"],
        "rbxcodesUrl": urls["rbxcodesUrl"],
    }


def build_update_feed(
    previous,
    rows,
    catalog,
    icons,
    *,
    site_base,
    game_path,
    fetched_ids,
    max_items=120,
):
    """Refresh the update feed.

    A new ``updated`` timestamp from Roblox is a real update: the previous
    timestamp is kept and the summary is taken from the description.
    Universes that were not fetched this run keep their previous entry.
    """
    by_id = {int(item["universeId"]): dict(item) for item in previous}
    for universe_id in fetched_ids:
        universe_id = int(universe_id)
        row = rows.get(universe_id)
        game = catalog.get(universe_id)
        if not row or not game:
            continue
        updated_at = row.get("updated") or ""
        icon = icons.get(universe_id) or ""
        existing = by_id.get(universe_id)
        if existing and existing.get("updatedAt") == updated_at:
            place_id = int(row.get("rootPlaceId") or game["placeId"])
            linked = dict(game)
            linked["placeId"] = place_id
            urls = game_urls(linked, site_base, game_path)
            existing["placeId"] = place_id
            existing["name"] = game["name"]
            existing["slug"] = game["slug"]
            existing["iconUrl"] = icon or existing.get("iconUrl") or ""
            existing["robloxUrl"] = urls["robloxUrl"]
            existing["rbxcodesUrl"] = urls["rbxcodesUrl"]
            continue
        previous_updated = existing.get("updatedAt") if existing else None
        summary = summarize_description(row.get("description") or "")
        by_id[universe_id] = _entry_from_row(
            game,
            row,
            icon or (existing or {}).get("iconUrl") or "",
            site_base,
            game_path,
            previous_updated,
            summary,
        )
    feed = list(by_id.values())
    feed.sort(key=lambda item: item.get("updatedAt") or "", reverse=True)
    return feed[:max_items]


def collect_game_rows(client, universe_ids, batch_size=50, on_error=None) -> dict:
    rows = {}
    for batch in chunked(list(universe_ids), batch_size):
        url = "https://games.roblox.com/v1/games?universeIds=" + ",".join(
            str(universe_id) for universe_id in batch
        )
        try:
            payload = client.get_json(url)
        except (HttpError, TimeoutError, ValueError, OSError) as exc:
            if on_error:
                on_error(f"games batch failed ({url}): {exc}")
            continue
        for row in payload.get("data") or []:
            if isinstance(row, dict) and row.get("id") is not None:
                rows[int(row["id"])] = row
        pause = getattr(client, "pause_between", None)
        if pause:
            pause()
    return rows


def collect_icons(client, universe_ids, batch_size=50, on_error=None) -> dict:
    icons = {}
    for batch in chunked(list(universe_ids), batch_size):
        joined = ",".join(str(universe_id) for universe_id in batch)
        url = (
            "https://thumbnails.roblox.com/v1/games/icons"
            f"?universeIds={joined}&returnPolicy=PlaceHolder&size=256x256&format=Png&isCircular=false"
        )
        try:
            payload = client.get_json(url)
        except (HttpError, TimeoutError, ValueError, OSError) as exc:
            if on_error:
                on_error(f"thumbnail batch failed: {exc}")
            continue
        for row in payload.get("data") or []:
            if row.get("state") == "Completed" and row.get("imageUrl") and row.get("targetId") is not None:
                icons[int(row["targetId"])] = row["imageUrl"]
        pause = getattr(client, "pause_between", None)
        if pause:
            pause()
    return icons
