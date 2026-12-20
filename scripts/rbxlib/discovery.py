"""Discover trending Roblox games that already publish real active codes.

Candidates come from public Roblox explore sorts and omni-search. A game is
added only when the official description lists at least one active code and
the universe, place, slug, or name is not already in the repo catalogs.
"""

from __future__ import annotations

import html
import re
import uuid
from pathlib import Path
from urllib.parse import urlencode

from rbxlib.catalog import load_catalog
from rbxlib.codes import extract_codes, merge_codes
from rbxlib.io import load_json, write_json
from rbxlib.schema import validate_changelog, validate_codes_document
from rbxlib.updates import collect_game_rows

EXPLORE_SORTS_URL = "https://apis.roblox.com/explore-api/v1/get-sorts"
OMNI_SEARCH_URL = "https://apis.roblox.com/search-api/omni-search"
WANTED_SORTS = {
    "top-trending",
    "up-and-coming",
    "top-playing-now",
    "fun-with-friends",
    "top-revisited",
}
DEFAULT_SEARCH_QUERIES = (
    "codes",
    "new codes",
    "simulator codes",
    "anime codes",
    "obby",
    "tycoon",
    "horror",
)
SPAM_NAME_RE = re.compile(
    r"\b(?:free\s+robux|ugc|ugc\s+codes?|promo\s+codes?|code\s+generator|free\s+codes|"
    r"working\s+codes|all\s+roblox\s+codes|roblox\s+codes|flex\s+ugc|claim\s+ugc|"
    r"redeem\s+codes?\s+hub|codes?\s+hub|test\s+place|baseplate)\b",
    re.I,
)
SESSION_ID = str(uuid.uuid4())


def normalize_name(value: str | None) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text)
    return re.sub(r"[^a-z0-9]", "", text.lower())


def slugify(name: str | None) -> str:
    text = html.unescape(str(name or "")).lower()
    text = text.replace("&", " and ").replace("+", " ").replace("'", "").replace("'", "")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:64].strip("-") or "game"


def clean_display_name(raw_name: str | None) -> str:
    text = html.unescape(str(raw_name or "")).strip()
    text = re.sub(r"\[[^\]]{1,40}\]", " ", text)
    text = re.sub(
        r"\((?:[^)]*(?:upd|update|new|code|event|beta|alpha|xmas|christmas|halloween|2x|fixed|release)[^)]*)\)",
        " ",
        text,
        flags=re.I,
    )
    text = re.sub(r"[^\x20-\x7E]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -:|!~*•")
    if len(text) < 3:
        text = re.sub(r"[^\x20-\x7E]+", " ", str(raw_name or "")).strip()
        text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 64:
        text = text[:64].rsplit(" ", 1)[0].strip() or text[:64].strip()
    return text or str(raw_name or "Game").strip() or "Game"


def is_spam_name(name: str | None) -> bool:
    return bool(SPAM_NAME_RE.search(str(name or "")))


class KnownGames:
    """Universe, place, slug, and normalized-name index of games already stored."""

    def __init__(self):
        self.universe_ids: set[int] = set()
        self.place_ids: set[int] = set()
        self.slugs: set[str] = set()
        self.names: set[str] = set()

    @classmethod
    def from_records(cls, catalog_games, registry, slugs) -> "KnownGames":
        known = cls()
        for game in catalog_games or []:
            if not isinstance(game, dict):
                continue
            known.add(
                universe_id=game.get("universeId"),
                place_id=game.get("placeId"),
                slug=game.get("slug"),
                name=game.get("name"),
            )
        if isinstance(registry, dict):
            for uid, slug in registry.items():
                known.add(universe_id=uid, slug=slug)
        for slug in slugs or []:
            known.add(slug=slug)
        return known

    def add(self, *, universe_id=None, place_id=None, slug=None, name=None) -> None:
        uid = _as_int(universe_id)
        pid = _as_int(place_id)
        if uid:
            self.universe_ids.add(uid)
        if pid:
            self.place_ids.add(pid)
        slug_text = str(slug or "").strip().lower()
        if slug_text:
            self.slugs.add(slug_text)
        name_key = normalize_name(name)
        if name_key:
            self.names.add(name_key)

    def contains(self, *, universe_id=None, place_id=None, slug=None, name=None) -> bool:
        uid = _as_int(universe_id)
        pid = _as_int(place_id)
        slug_text = str(slug or "").strip().lower()
        name_key = normalize_name(name)
        if uid and uid in self.universe_ids:
            return True
        if pid and pid in self.place_ids:
            return True
        if slug_text and slug_text in self.slugs:
            return True
        if name_key and name_key in self.names:
            return True
        return False


def unique_slug(name: str, known: KnownGames, universe_id: int) -> str:
    base = slugify(name)
    if base not in known.slugs:
        return base
    suffixed = f"{base}-{int(universe_id)}"
    if suffixed not in known.slugs:
        return suffixed
    return f"{base}-{int(universe_id)}-new"


def load_known_games(root: Path) -> KnownGames:
    catalog_path = root / "config" / "games-catalog.json"
    catalog_games = load_catalog(catalog_path) if catalog_path.exists() else []
    registry = load_json(root / "data" / "registry-slugs.json", {})
    slugs_doc = load_json(root / "data" / "games-slugs.json", {})
    slugs = slugs_doc.get("slugs") if isinstance(slugs_doc, dict) else []
    return KnownGames.from_records(catalog_games, registry, slugs)


def active_codes_from_description(description: str | None) -> list[dict]:
    return [item for item in extract_codes(description) if item.get("status") == "active"]


def parse_explore_sorts(payload) -> list[dict]:
    games = []
    if not isinstance(payload, dict):
        return games
    for sort_obj in payload.get("sorts") or []:
        if not isinstance(sort_obj, dict):
            continue
        if sort_obj.get("contentType") != "Games":
            continue
        sort_id = str(sort_obj.get("sortId") or "explore")
        if WANTED_SORTS and sort_id not in WANTED_SORTS:
            continue
        for raw in sort_obj.get("games") or []:
            parsed = _candidate_from_explore(raw, source=f"roblox-explore:{sort_id}")
            if parsed:
                games.append(parsed)
    return games


def parse_omni_search(payload, *, source: str) -> list[dict]:
    games = []
    if not isinstance(payload, dict):
        return games
    for group in payload.get("searchResults") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("contents") or []:
            if not isinstance(item, dict):
                continue
            content_type = item.get("contentGroupType") or group.get("contentGroupType")
            if content_type and content_type != "Game":
                continue
            parsed = _candidate_from_explore(item, source=source)
            if parsed:
                games.append(parsed)
    return games


def collect_candidates(client, *, search_queries=None) -> tuple[list[dict], list[str]]:
    """Fetch trending/rising games. Source errors are recorded and skipped."""
    merged: dict[int, dict] = {}
    errors: list[str] = []
    queries = list(search_queries if search_queries is not None else DEFAULT_SEARCH_QUERIES)

    explore_url = f"{EXPLORE_SORTS_URL}?{urlencode({'sessionId': SESSION_ID})}"
    try:
        payload = client.get_json(explore_url)
        for game in parse_explore_sorts(payload):
            _merge_candidate(merged, game)
    except Exception as exc:
        errors.append(f"roblox-explore failed: {exc}")
    _pause(client)

    for query in queries:
        params = urlencode(
            {
                "searchQuery": query,
                "sessionId": SESSION_ID,
                "pageType": "all",
            }
        )
        try:
            payload = client.get_json(f"{OMNI_SEARCH_URL}?{params}")
            for game in parse_omni_search(payload, source=f"roblox-search:{query}"):
                _merge_candidate(merged, game)
        except Exception as exc:
            errors.append(f"roblox-search {query!r} failed: {exc}")
        _pause(client)

    ranked = sorted(
        merged.values(),
        key=lambda item: (-int(item.get("playerCount") or 0), int(item["universeId"])),
    )
    return ranked, errors


def qualify_games(candidates, descriptions, known: KnownGames, *, max_games: int = 8) -> list[dict]:
    selected = []
    seen_uids: set[int] = set()
    ranked = sorted(
        [item for item in candidates or [] if isinstance(item, dict)],
        key=lambda item: (-int(item.get("playerCount") or 0), int(item.get("universeId") or 0)),
    )
    for candidate in ranked:
        if len(selected) >= max(0, int(max_games)):
            break
        uid = _as_int(candidate.get("universeId"))
        pid = _as_int(candidate.get("placeId") or candidate.get("rootPlaceId"))
        raw_name = str(candidate.get("name") or "")
        if not uid or not pid or uid in seen_uids:
            continue
        if candidate.get("isSponsored"):
            continue
        display = clean_display_name(raw_name)
        if is_spam_name(raw_name) or is_spam_name(display):
            continue
        slug = slugify(display)
        if known.contains(universe_id=uid, place_id=pid, slug=slug, name=display) or known.contains(
            name=raw_name
        ):
            continue
        row = (descriptions or {}).get(uid) or (descriptions or {}).get(str(uid))
        if not isinstance(row, dict):
            continue
        codes = active_codes_from_description(row.get("description") or "")
        if not codes:
            continue
        place_id = _as_int(row.get("rootPlaceId")) or pid
        final_slug = unique_slug(display, known, uid)
        if known.contains(slug=final_slug):
            continue
        record = {
            "universeId": uid,
            "placeId": place_id,
            "slug": final_slug,
            "name": display,
            "curated": False,
            "codes": codes,
            "sourceUrl": f"https://www.roblox.com/games/{place_id}",
            "source": candidate.get("source") or "roblox",
        }
        selected.append(record)
        seen_uids.add(uid)
        known.add(universe_id=uid, place_id=place_id, slug=final_slug, name=display)
    return selected


def apply_discoveries(root: Path, games: list[dict], *, now: str) -> dict:
    """Insert qualifying games into the catalog, slug registries, and codes files."""
    root = Path(root)
    known = load_known_games(root)
    accepted = []
    for game in games or []:
        uid = _as_int(game.get("universeId"))
        pid = _as_int(game.get("placeId"))
        slug = str(game.get("slug") or "").strip()
        name = str(game.get("name") or "").strip()
        codes = [item for item in (game.get("codes") or []) if item.get("status") == "active" and item.get("code")]
        if not uid or not pid or not slug or not name or not codes:
            continue
        if known.contains(universe_id=uid, place_id=pid, slug=slug, name=name):
            continue
        accepted.append(
            {
                "universeId": uid,
                "placeId": pid,
                "slug": slug,
                "name": name,
                "curated": False,
                "codes": codes,
                "sourceUrl": game.get("sourceUrl") or f"https://www.roblox.com/games/{pid}",
            }
        )
        known.add(universe_id=uid, place_id=pid, slug=slug, name=name)

    if not accepted:
        return {"added": 0, "games": []}

    catalog_path = root / "config" / "games-catalog.json"
    catalog_doc = load_json(catalog_path, {"curatedCount": 0, "totalCount": 0, "games": []})
    catalog_games = list(catalog_doc.get("games") or [])
    insert_at = 0
    for index, game in enumerate(catalog_games):
        if game.get("curated"):
            insert_at = index + 1
    for offset, game in enumerate(accepted):
        catalog_games.insert(
            insert_at + offset,
            {
                "universeId": game["universeId"],
                "placeId": game["placeId"],
                "slug": game["slug"],
                "name": game["name"],
                "curated": False,
            },
        )
    catalog_doc["games"] = catalog_games
    catalog_doc["totalCount"] = len(catalog_games)
    catalog_doc["curatedCount"] = sum(1 for game in catalog_games if game.get("curated"))
    write_json(catalog_path, catalog_doc)

    registry_path = root / "data" / "registry-slugs.json"
    registry = load_json(registry_path, {})
    if not isinstance(registry, dict):
        registry = {}
    for game in accepted:
        registry[str(game["universeId"])] = game["slug"]
    write_json(registry_path, registry)

    slugs_path = root / "data" / "games-slugs.json"
    slugs_doc = load_json(slugs_path, {"updatedAt": now, "count": 0, "slugs": []})
    slug_list = list(slugs_doc.get("slugs") or [])
    existing_slugs = set(slug_list)
    for game in accepted:
        if game["slug"] not in existing_slugs:
            slug_list.append(game["slug"])
            existing_slugs.add(game["slug"])
    slug_list = sorted(set(slug_list))
    slugs_doc["slugs"] = slug_list
    slugs_doc["count"] = len(slug_list)
    slugs_doc["updatedAt"] = now
    write_json(slugs_path, slugs_doc)

    found = []
    checked_ids = set()
    for game in accepted:
        checked_ids.add(game["universeId"])
        for code in game["codes"]:
            found.append(
                {
                    "gameSlug": game["slug"],
                    "gameName": game["name"],
                    "universeId": game["universeId"],
                    "code": code["code"],
                    "reward": code.get("reward") or "",
                    "status": "active",
                    "sourceUrl": game["sourceUrl"],
                    "official": True,
                    "source": "roblox-description",
                }
            )

    codes_path = root / "data" / "codes.json"
    existing = load_json(codes_path, {"codes": []})
    merged, changelog = merge_codes(
        existing.get("codes") or [],
        found,
        checked_universe_ids=checked_ids,
        checked_feed_urls=set(),
        checked_feed_universe_ids=set(),
        now=now,
    )
    checked_games = dict(existing.get("checkedGames") or {})
    for game in accepted:
        checked_games[game["slug"]] = now
    document = {
        "generatedAt": now,
        "checkedGames": dict(sorted(checked_games.items())),
        "codes": merged,
    }
    change_document = {
        "generatedAt": now,
        "discovered": changelog["discovered"],
        "removed": changelog["removed"],
    }
    errors = validate_codes_document(document) + validate_changelog(change_document)
    if errors:
        raise ValueError("refusing to write invalid codes JSON: " + "; ".join(errors))
    write_json(codes_path, document)
    write_json(root / "data" / "codes-changelog.json", change_document)
    return {"added": len(accepted), "games": accepted}


def fetch_descriptions(client, universe_ids, *, batch_size=50) -> dict:
    rows = collect_game_rows(
        client,
        list(universe_ids),
        batch_size=batch_size,
        on_error=lambda message: None,
    )
    return rows


def _candidate_from_explore(raw, *, source: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    if raw.get("isSponsored"):
        return None
    uid = _as_int(raw.get("universeId"))
    pid = _as_int(raw.get("rootPlaceId") or raw.get("placeId"))
    name = str(raw.get("name") or "").strip()
    if not uid or not pid or not name:
        return None
    return {
        "universeId": uid,
        "placeId": pid,
        "name": name,
        "playerCount": _as_int(raw.get("playerCount")) or 0,
        "isSponsored": False,
        "source": source,
    }


def _merge_candidate(merged: dict[int, dict], game: dict) -> None:
    uid = int(game["universeId"])
    current = merged.get(uid)
    if current is None:
        merged[uid] = game
        return
    preferred = game if int(game.get("playerCount") or 0) > int(current.get("playerCount") or 0) else current
    other = current if preferred is game else game
    if "codes" in str(other.get("source") or "") and "codes" not in str(preferred.get("source") or ""):
        preferred = dict(preferred)
        preferred["source"] = other["source"]
    merged[uid] = preferred


def _pause(client) -> None:
    pause = getattr(client, "pause_between", None)
    if pause:
        pause()


def _as_int(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0
