"""Daily visit snapshots and a Top list by real visit growth.

Live concurrent player counts (``playing``) are never stored.
``historyDays`` is the number of days between the oldest and newest snapshot
actually used. Growth is never filled in when that span does not exist.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from rbxlib.urls import game_urls

BASIS_NOTES = {
    "30-day": (
        "Ranked by visit growth over 30 days. historyDays is the real snapshot span."
    ),
    "available-delta": (
        "Fewer than 30 days of snapshots exist. Ranked by visit growth across the "
        "available history. historyDays is the real span; growth is not estimated."
    ),
    "total-visits": (
        "Only one snapshot exists, so visit growth cannot be calculated. "
        "Ranked by total visits. Growth is not estimated."
    ),
}


def _parse_date(value: str):
    return datetime.strptime(value, "%Y-%m-%d").date()


def prune_snapshots(snapshots, *, today: str, retention_days: int = 45) -> list[dict]:
    today_date = _parse_date(today)
    kept = []
    for snapshot in snapshots:
        age = (today_date - _parse_date(snapshot["date"])).days
        if age <= retention_days:
            kept.append(snapshot)
    kept.sort(key=lambda item: item["date"])
    return kept


def append_snapshot(snapshots, date: str, visits_by_universe) -> list[dict]:
    visits = {str(universe_id): int(count) for universe_id, count in visits_by_universe.items()}
    kept = [snapshot for snapshot in snapshots if snapshot.get("date") != date]
    kept.append({"date": date, "visits": visits})
    kept.sort(key=lambda item: item["date"])
    return kept


def _points(snapshots, universe_id):
    key = str(universe_id)
    points = []
    for snapshot in snapshots:
        visits = snapshot.get("visits") or {}
        if key in visits:
            points.append((_parse_date(snapshot["date"]), int(visits[key])))
    points.sort(key=lambda item: item[0])
    return points


def compute_growth(snapshots, universe_id, window_days=30):
    points = _points(snapshots, universe_id)
    if not points:
        return None
    latest_date, latest_visits = points[-1]
    oldest_date, oldest_visits = points[0]
    span = (latest_date - oldest_date).days
    target = latest_date - timedelta(days=window_days)
    baseline = None
    for date, visits in points:
        if date <= target and date != latest_date:
            baseline = (date, visits)
    if baseline is not None:
        return {
            "visits": latest_visits,
            "visitsGrowth": latest_visits - baseline[1],
            "growthBasis": "30-day",
            "historyDays": span,
        }
    if span > 0:
        return {
            "visits": latest_visits,
            "visitsGrowth": latest_visits - oldest_visits,
            "growthBasis": "available-delta",
            "historyDays": span,
        }
    return {
        "visits": latest_visits,
        "visitsGrowth": None,
        "growthBasis": "total-visits",
        "historyDays": span,
    }


def _archive_span(snapshots) -> int:
    if not snapshots:
        return 0
    dates = [_parse_date(snapshot["date"]) for snapshot in snapshots]
    return (max(dates) - min(dates)).days


def _document_basis(games: list[dict]) -> str:
    bases = {game["growthBasis"] for game in games}
    if "30-day" in bases:
        return "30-day"
    if "available-delta" in bases:
        return "available-delta"
    return "total-visits"


def build_monthly_top(
    snapshots,
    games,
    *,
    icons,
    site_base,
    game_path,
    window_days,
    top_n,
    generated_at,
):
    ranked = []
    for game in games:
        growth = compute_growth(snapshots, game["universeId"], window_days)
        if growth is None:
            continue
        urls = game_urls(game, site_base, game_path)
        icon = icons.get(game["universeId"]) or icons.get(str(game["universeId"])) or ""
        ranked.append(
            {
                "universeId": int(game["universeId"]),
                "placeId": int(game["placeId"]),
                "slug": game["slug"],
                "name": game["name"],
                "visits": growth["visits"],
                "visitsGrowth": growth["visitsGrowth"],
                "growthBasis": growth["growthBasis"],
                "historyDays": growth["historyDays"],
                "iconUrl": icon,
                "robloxUrl": urls["robloxUrl"],
                "rbxcodesUrl": urls["rbxcodesUrl"],
            }
        )
    ranked.sort(
        key=lambda game: (
            0 if game["visitsGrowth"] is not None else 1,
            -(game["visitsGrowth"] or 0),
            -game["visits"],
            game["name"].casefold(),
            game["universeId"],
        )
    )
    basis = _document_basis(ranked)
    rows = []
    for index, game in enumerate(ranked[:top_n], start=1):
        rows.append(
            {
                "rank": index,
                "universeId": game["universeId"],
                "placeId": game["placeId"],
                "slug": game["slug"],
                "name": game["name"],
                "visits": game["visits"],
                "visitsGrowth": game["visitsGrowth"],
                "growthBasis": game["growthBasis"],
                "historyDays": game["historyDays"],
                "iconUrl": game["iconUrl"],
                "robloxUrl": game["robloxUrl"],
                "rbxcodesUrl": game["rbxcodesUrl"],
            }
        )
    return {
        "generatedAt": generated_at,
        "windowDays": window_days,
        "historyDays": _archive_span(snapshots),
        "basis": basis,
        "basisNote": BASIS_NOTES[basis],
        "games": rows,
    }
