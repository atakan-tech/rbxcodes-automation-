"""Roblox Virtual Events, filtered to upcoming and currently live ones.

Roblox returns ``eventStatus: active`` for a published event even after it
has ended. Live versus upcoming is decided from ``eventTime``, not from that
field alone. Cancelled, moderated, and unpublished events are dropped.
"""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import quote

from rbxlib.http import HttpError
from rbxlib.urls import game_urls

SKIPPED_STATUSES = {"cancelled", "canceled", "moderated", "unpublished"}


def parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_virtual_events(payload, *, game, now, site_base, game_path) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    urls = game_urls(game, site_base, game_path)
    events = []
    for raw in payload.get("data") or []:
        if not isinstance(raw, dict):
            continue
        raw_status = str(raw.get("eventStatus") or "").casefold()
        if raw_status in SKIPPED_STATUSES:
            continue
        times = raw.get("eventTime") if isinstance(raw.get("eventTime"), dict) else {}
        start = parse_time(times.get("startUtc"))
        end = parse_time(times.get("endUtc"))
        if start is None or end is None or end < now:
            continue
        if start <= now <= end:
            event_status = "active"
        elif start > now:
            event_status = "upcoming"
        else:
            continue
        event_id = str(raw.get("id") or "").strip()
        if not event_id:
            continue
        events.append(
            {
                "eventId": event_id,
                "universeId": int(game["universeId"]),
                "slug": game["slug"],
                "gameName": game["name"],
                "title": raw.get("title") or "",
                "description": raw.get("description") or "",
                "startTime": times.get("startUtc"),
                "endTime": times.get("endUtc"),
                "eventStatus": event_status,
                "eventUrl": f"https://www.roblox.com/events/{event_id}",
                "rbxcodesUrl": urls["rbxcodesUrl"],
            }
        )
    events.sort(key=lambda item: item["startTime"] or "")
    return events


def fetch_virtual_events(client, universe_id, on_error=None):
    """Follow cursor pages. Returns the payload, or None when the request fails."""
    combined = []
    cursor = ""
    seen = set()
    for _page in range(5):
        url = f"https://apis.roblox.com/virtual-events/v1/universes/{universe_id}/virtual-events"
        if cursor:
            url = f"{url}?cursor={quote(cursor)}"
        try:
            payload = client.get_json(url)
        except (HttpError, TimeoutError, ValueError, OSError) as exc:
            if on_error:
                on_error(f"virtual events failed for {universe_id}: {exc}")
            return None
        if not isinstance(payload, dict):
            return None
        data = payload.get("data") or []
        if isinstance(data, list):
            combined.extend(item for item in data if isinstance(item, dict))
        next_cursor = payload.get("nextPageCursor") or ""
        if not next_cursor or next_cursor in seen:
            break
        seen.add(next_cursor)
        cursor = next_cursor
        pause = getattr(client, "pause_between", None)
        if pause:
            pause()
    return {"data": combined}


def merge_event_lists(previous, fresh_by_universe, fetched_ids) -> list[dict]:
    fetched = {int(item) for item in fetched_ids}
    kept = [dict(event) for event in previous if int(event["universeId"]) not in fetched]
    fresh = []
    for universe_id in fetched:
        fresh.extend(fresh_by_universe.get(universe_id, []))
    combined = kept + fresh
    combined.sort(key=lambda event: event.get("startTime") or "")
    return combined
