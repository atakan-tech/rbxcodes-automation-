"""Turn a public RSS or Atom feed into code observations.

Items that do not name a catalog game are ignored. Feed codes stay
``unverified`` unless the feed itself marks them expired. They never become
``active`` — that status is reserved for the official game description.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from rbxlib.codes import extract_codes


def _text(element) -> str:
    if element is None or element.text is None:
        return ""
    return element.text.strip()


def _strip_tags(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value or "")


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _child_text(element, name: str) -> str:
    for child in element:
        if _local(child.tag) == name:
            return "".join(child.itertext()).strip()
    return ""


def _link(element) -> str:
    link = _child_text(element, "link")
    if link:
        return link
    for child in element:
        if _local(child.tag) == "link":
            href = child.attrib.get("href")
            if href:
                return href.strip()
    return ""


def _items(root):
    for element in root.iter():
        if _local(element.tag) in {"item", "entry"}:
            title = _strip_tags(_child_text(element, "title"))
            description = _strip_tags(
                _child_text(element, "description") or _child_text(element, "summary") or _child_text(element, "content")
            )
            yield title, description, _link(element)


def match_games(text: str, games: list[dict]) -> list[dict]:
    haystack = text.casefold()
    hits = []
    for game in games:
        phrases = [game["name"], game["slug"].replace("-", " ")]
        best = 0
        for phrase in phrases:
            folded = phrase.casefold().strip()
            if len(folded) < 4:
                continue
            if folded in haystack:
                best = max(best, len(folded))
        if best:
            hits.append((best, game))
    hits.sort(key=lambda item: -item[0])
    kept = []
    for _length, game in hits:
        name = game["name"].casefold()
        if any(
            name != other["name"].casefold() and name in other["name"].casefold()
            for other in kept
        ):
            continue
        kept.append(game)
    return kept


def codes_from_feed(xml_text: str, games: list[dict], *, feed_url: str, game_slug: str | None = None):
    if not xml_text or not str(xml_text).strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    bound = None
    if game_slug:
        bound = next((game for game in games if game["slug"] == game_slug), None)
        if bound is None:
            return []

    found = []
    for title, description, link in _items(root):
        blob = f"{title}\n{description}".strip()
        if not blob:
            continue
        matched = [bound] if bound is not None else match_games(blob, games)
        if not matched:
            continue
        codes = extract_codes(blob)
        if not codes:
            continue
        source_url = link or feed_url
        for game in matched:
            for code in codes:
                status = "expired" if code["status"] == "expired" else "unverified"
                found.append(
                    {
                        "gameSlug": game["slug"],
                        "gameName": game["name"],
                        "universeId": int(game["universeId"]),
                        "code": code["code"],
                        "reward": code["reward"],
                        "status": status,
                        "sourceUrl": source_url,
                        "official": False,
                        "feedUrl": feed_url,
                    }
                )
    return found
