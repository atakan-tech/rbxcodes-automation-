"""Shape checks for the JSON files the site will read."""

from __future__ import annotations

CODE_FIELDS = (
    "gameSlug",
    "gameName",
    "universeId",
    "code",
    "reward",
    "status",
    "sourceUrl",
    "firstSeenAt",
    "lastCheckedAt",
)
CODE_STATUSES = {"active", "expired", "unverified"}

UPDATE_FIELDS = (
    "universeId",
    "placeId",
    "slug",
    "name",
    "updatedAt",
    "previousUpdatedAt",
    "summary",
    "iconUrl",
    "robloxUrl",
    "rbxcodesUrl",
)

EVENT_FIELDS = (
    "eventId",
    "universeId",
    "slug",
    "gameName",
    "title",
    "description",
    "startTime",
    "endTime",
    "eventStatus",
    "eventUrl",
    "rbxcodesUrl",
)
EVENT_STATUSES = {"active", "upcoming"}

RANK_FIELDS = (
    "rank",
    "universeId",
    "placeId",
    "slug",
    "name",
    "visits",
    "visitsGrowth",
    "growthBasis",
    "historyDays",
    "iconUrl",
    "robloxUrl",
    "rbxcodesUrl",
)
GROWTH_BASES = {"30-day", "available-delta", "total-visits"}


def _require(record, fields, label, errors):
    if not isinstance(record, dict):
        errors.append(f"{label} must be an object")
        return
    for field in fields:
        if field not in record:
            errors.append(f"{label} missing {field}")


def _reject_playing(value, label, errors):
    if isinstance(value, dict):
        if "playing" in value:
            errors.append(f"{label} must not include playing")
        for key, item in value.items():
            _reject_playing(item, f"{label}.{key}", errors)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_playing(item, f"{label}[{index}]", errors)


def validate_code_record(record, label="code") -> list[str]:
    errors: list[str] = []
    _require(record, CODE_FIELDS, label, errors)
    if not isinstance(record, dict):
        return errors
    if record.get("status") not in CODE_STATUSES:
        errors.append(f"{label}.status invalid")
    if not isinstance(record.get("reward"), str):
        errors.append(f"{label}.reward must be a string")
    if not isinstance(record.get("universeId"), int):
        errors.append(f"{label}.universeId must be an integer")
    if not isinstance(record.get("code"), str) or not record.get("code"):
        errors.append(f"{label}.code must be a non-empty string")
    return errors


def validate_codes_document(document) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["document must be an object"]
    for key in ("generatedAt", "codes"):
        if key not in document:
            errors.append(f"missing {key}")
    if not isinstance(document.get("codes"), list):
        errors.append("codes must be a list")
        return errors
    for index, record in enumerate(document["codes"]):
        errors.extend(validate_code_record(record, f"codes[{index}]"))
    checked_games = document.get("checkedGames")
    if checked_games is not None:
        if not isinstance(checked_games, dict):
            errors.append("checkedGames must be an object")
        else:
            for slug, stamp in checked_games.items():
                if not isinstance(slug, str) or not slug.strip():
                    errors.append("checkedGames keys must be non-empty strings")
                    break
                if not isinstance(stamp, str) or not stamp.strip():
                    errors.append(f"checkedGames[{slug}] must be a non-empty string")
                    break
    return errors


def validate_changelog(document) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["document must be an object"]
    for key in ("generatedAt", "discovered", "removed"):
        if key not in document:
            errors.append(f"missing {key}")
    for name in ("discovered", "removed"):
        rows = document.get(name)
        if not isinstance(rows, list):
            errors.append(f"{name} must be a list")
            continue
        for index, record in enumerate(rows):
            errors.extend(validate_code_record(record, f"{name}[{index}]"))
    return errors


def validate_updates(document) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["document must be an object"]
    for key in ("generatedAt", "updates"):
        if key not in document:
            errors.append(f"missing {key}")
    rows = document.get("updates")
    if not isinstance(rows, list):
        return errors + ["updates must be a list"]
    for index, record in enumerate(rows):
        label = f"updates[{index}]"
        _require(record, UPDATE_FIELDS, label, errors)
        if isinstance(record, dict):
            if not isinstance(record.get("summary"), str):
                errors.append(f"{label}.summary must be a string")
            previous = record.get("previousUpdatedAt")
            if previous is not None and not isinstance(previous, str):
                errors.append(f"{label}.previousUpdatedAt must be a string or null")
    return errors


def validate_live_events(document) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["document must be an object"]
    for key in ("generatedAt", "events"):
        if key not in document:
            errors.append(f"missing {key}")
    rows = document.get("events")
    if not isinstance(rows, list):
        return errors + ["events must be a list"]
    for index, record in enumerate(rows):
        label = f"events[{index}]"
        _require(record, EVENT_FIELDS, label, errors)
        if isinstance(record, dict) and record.get("eventStatus") not in EVENT_STATUSES:
            errors.append(f"{label}.eventStatus invalid")
    return errors


def validate_monthly_top(document) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["document must be an object"]
    for key in ("generatedAt", "windowDays", "historyDays", "basis", "basisNote", "games"):
        if key not in document:
            errors.append(f"missing {key}")
    if document.get("basis") not in GROWTH_BASES:
        errors.append("basis invalid")
    if not isinstance(document.get("basisNote"), str):
        errors.append("basisNote must be a string")
    rows = document.get("games")
    if not isinstance(rows, list):
        return errors + ["games must be a list"]
    for index, record in enumerate(rows):
        label = f"games[{index}]"
        _require(record, RANK_FIELDS, label, errors)
        if not isinstance(record, dict):
            continue
        if record.get("growthBasis") not in GROWTH_BASES:
            errors.append(f"{label}.growthBasis invalid")
        growth = record.get("visitsGrowth")
        if growth is not None and not isinstance(growth, int):
            errors.append(f"{label}.visitsGrowth must be an integer or null")
        if record.get("growthBasis") == "total-visits" and growth is not None:
            errors.append(f"{label}.visitsGrowth must be null for total-visits")
    _reject_playing(document, "monthly-top", errors)
    return errors
