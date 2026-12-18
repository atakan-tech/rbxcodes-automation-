#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backfill_expired_codes.py
=========================

Sammelt abgelaufene (expired) Roblox-Codes für den Spielekatalog von
rbxcodes.online und merged sie in ``data/expired-codes.json``.

Ablauf pro Lauf
---------------
1. Slugs laden: Cache ``data/games-slugs.json`` (volle Spieleliste) + neue ``/codes/<slug>``
   aus ``https://rbxcodes.online/sitemap.xml`` werden zusammengeführt (bestehende bleiben erhalten).
2. Die nächsten ``--batch-size`` noch nicht geprüften Spiele bestimmen
   (Fortschritt in ``data/expired-backfill-state.json``).
3. Pro Spiel:
   a) Live-Seite ``https://rbxcodes.online/codes/<slug>`` laden. Alles, was dort
      außerhalb von ``<details class="expired-fold">`` steht, gilt als "aktiv".
   b) Öffentliche Quellen (Pro Game Guides, Beebom, Pocket Tactics, Fandom-Wiki)
      nach Abschnitten wie "Expired Codes" durchsuchen.
   c) Kandidaten, die auf der Live-Seite aktiv sind, werden verworfen.
   d) Neue Codes werden (case-insensitive dedupliziert) ANGEHÄNGT.
4. Fortschritt + Ergebnis schreiben, Statistik ausgeben.

Strikte Merge-Regel
-------------------
Bestehende Einträge in ``data/expired-codes.json`` werden nie gelöscht, nie
verändert und nie umsortiert. Vor jedem Schreiben wird per Selbsttest geprüft,
dass alle alten Einträge unverändert vorhanden sind. Ist die Datei defekt,
bricht das Skript ab, statt sie zu überschreiben.

Abhängigkeiten: ``requests``, ``beautifulsoup4`` (Python 3.11+).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib import robotparser
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

# --------------------------------------------------------------------------- #
# Konstanten
# --------------------------------------------------------------------------- #

SITE = "https://rbxcodes.online"
SITEMAP_URL = f"{SITE}/sitemap.xml"
LIVE_URL_TEMPLATE = f"{SITE}/codes/{{slug}}"

USER_AGENT = (
    "Mozilla/5.0 (compatible; RbxCodesBackfill/1.0; "
    "+https://rbxcodes.online; respects robots.txt)"
)
ROBOTS_TOKEN = "RbxCodesBackfill"

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = REPO_ROOT / "data"

SLUG_URL_RE = re.compile(
    r"^https?://(?:www\.)?rbxcodes\.online/codes/([A-Za-z0-9][A-Za-z0-9_\-]*)/?$"
)
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")

MAX_LIVE_ATTEMPTS = 3          # so oft wird eine nicht erreichbare Live-Seite neu versucht
MAX_CODES_PER_SOURCE = 200     # Schutz gegen kaputte/riesige Seiten
SAVE_EVERY_N_GAMES = 10        # Zwischenspeichern, falls der Lauf abgebrochen wird
SLUG_CACHE_MAX_AGE_HOURS = 24


def log(message: str) -> None:
    print(message, flush=True)


# --------------------------------------------------------------------------- #
# HTTP (höflich: User-Agent, Pausen, Timeouts, robots.txt, 1 Retry)
# --------------------------------------------------------------------------- #

@dataclass
class Response:
    kind: str                      # ok | missing | blocked | error
    status: Optional[int] = None
    text: str = ""


class Http:
    """Dünner requests-Wrapper. Wirft nie Exceptions nach außen."""

    def __init__(self, min_delay: float, max_delay: float, timeout: int = 25) -> None:
        self.min_delay = min_delay
        self.max_delay = max(max_delay, min_delay)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.8,de;q=0.5",
            }
        )
        self._last_request = 0.0
        self._robots: dict[str, Optional[robotparser.RobotFileParser]] = {}
        self.request_count = 0

    def _throttle(self) -> None:
        """Globale Pause zwischen JEDEM Request (min_delay..max_delay Sekunden)."""
        gap = random.uniform(self.min_delay, self.max_delay)
        wait = self._last_request + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _fetch(self, url: str) -> Response:
        for attempt in (1, 2):
            self._throttle()
            try:
                resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            except requests.RequestException:
                self._last_request = time.monotonic()
                if attempt == 1:
                    time.sleep(5)
                    continue
                return Response("error")
            self._last_request = time.monotonic()
            self.request_count += 1
            status = resp.status_code

            if status == 200:
                ctype = resp.headers.get("Content-Type", "").lower()
                encoding = resp.encoding if "charset" in ctype else "utf-8"
                try:
                    text = resp.content.decode(encoding or "utf-8", errors="replace")
                except LookupError:
                    text = resp.content.decode("utf-8", errors="replace")
                return Response("ok", status, text)
            if status in (404, 410):
                return Response("missing", status)
            if status in (429, 500, 502, 503, 504) and attempt == 1:
                retry_after = resp.headers.get("Retry-After", "")
                time.sleep(min(int(retry_after), 30) if retry_after.isdigit() else 5)
                continue
            return Response("error", status)  # z. B. 403: einfach überspringen
        return Response("error")

    @staticmethod
    def _robots_key(netloc: str) -> str:
        # Alle Fandom-Wikis teilen sich dieselbe robots.txt-Policy -> nur einmal laden.
        return "fandom.com" if netloc.endswith(".fandom.com") else netloc

    def allowed(self, url: str) -> bool:
        parts = urlparse(url)
        key = self._robots_key(parts.netloc)
        if key not in self._robots:
            parser: Optional[robotparser.RobotFileParser] = None
            resp = self._fetch(f"{parts.scheme}://{parts.netloc}/robots.txt")
            if resp.kind == "ok":
                parser = robotparser.RobotFileParser()
                parser.parse(resp.text.splitlines())
            self._robots[key] = parser  # None = keine/unlesbare robots.txt -> erlaubt
        parser = self._robots[key]
        return True if parser is None else parser.can_fetch(ROBOTS_TOKEN, url)

    def get(self, url: str, respect_robots: bool = True) -> Response:
        if respect_robots and not self.allowed(url):
            return Response("blocked")
        return self._fetch(url)


# --------------------------------------------------------------------------- #
# JSON-Helfer
# --------------------------------------------------------------------------- #

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def read_json(path: Path) -> Optional[object]:
    """Liest JSON. Fehlt die Datei -> None. Defekte Datei -> ValueError."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} ist nicht lesbar/valide: {exc}") from exc


def write_json(path: Path, payload: object) -> None:
    """Atomar schreiben (tmp-Datei + os.replace), damit nie halbe Dateien entstehen."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------------- #
# Slugs (sitemap.xml -> data/games-slugs.json)
# --------------------------------------------------------------------------- #

def fetch_sitemap_slugs(http: Http) -> Optional[list[str]]:
    """Alle /codes/<slug>-URLs (ohne Sprachpräfix) aus Sitemap bzw. Sitemap-Index."""
    queue = [SITEMAP_URL]
    seen_maps: set[str] = set()
    slugs: list[str] = []
    seen_slugs: set[str] = set()
    fetched_any = False

    while queue and len(seen_maps) < 60:
        url = queue.pop(0)
        if url in seen_maps:
            continue
        seen_maps.add(url)
        resp = http.get(url, respect_robots=False)
        if resp.kind != "ok":
            log(f"  Sitemap nicht ladbar: {url} ({resp.kind} {resp.status or ''})")
            continue
        try:
            root = ET.fromstring(resp.text.encode("utf-8"))
        except ET.ParseError:
            log(f"  Sitemap nicht parsebar: {url}")
            continue
        fetched_any = True
        is_index = root.tag.rsplit("}", 1)[-1] == "sitemapindex"
        for elem in root.iter():
            if elem.tag.rsplit("}", 1)[-1] != "loc" or not elem.text:
                continue
            loc = elem.text.strip()
            if is_index:
                queue.append(loc)
                continue
            match = SLUG_URL_RE.match(loc)
            if match and match.group(1) not in seen_slugs:
                seen_slugs.add(match.group(1))
                slugs.append(match.group(1))
    return slugs if fetched_any and slugs else None


def load_catalogue(http: Http, cache_path: Path, force_refresh: bool) -> list[str]:
    """Slug-Liste aus frischem Cache, sonst aus der Sitemap (Fallback: alter Cache)."""
    cache: Optional[dict] = None
    try:
        raw = read_json(cache_path)
        cache = raw if isinstance(raw, dict) else None
    except ValueError as exc:
        log(f"WARNUNG: {exc} -> Cache wird ignoriert.")

    cached_slugs = [s for s in (cache or {}).get("slugs", []) if isinstance(s, str)]
    fresh = False
    if cache and cached_slugs and cache.get("updatedAt"):
        try:
            age = utc_now() - datetime.fromisoformat(cache["updatedAt"].replace("Z", "+00:00"))
            fresh = age.total_seconds() < SLUG_CACHE_MAX_AGE_HOURS * 3600
        except ValueError:
            fresh = False

    if fresh and not force_refresh:
        log(f"Slug-Cache aktuell: {len(cached_slugs)} Spiele.")
        return cached_slugs

    log("Lade Slugs aus der Sitemap ...")
    slugs = fetch_sitemap_slugs(http)
    if slugs:
        # Merge statt Ersetzen: bestehende Cache-Slugs (z. B. die volle Spieleliste)
        # bleiben erhalten, auch wenn die Sitemap (Smart-Mix) nur noch wenige Spiele listet.
        merged = list(cached_slugs)
        known = set(merged)
        added = 0
        for s in slugs:
            if s not in known:
                known.add(s)
                merged.append(s)
                added += 1
        payload = dict(cache) if isinstance(cache, dict) else {}
        payload.update(
            {"updatedAt": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"), "count": len(merged), "slugs": merged}
        )
        write_json(cache_path, payload)
        log(f"  {len(slugs)} Slugs in der Sitemap, {added} neu -> {len(merged)} Slugs im Cache (bestehende bleiben erhalten).")
        return merged
    if cached_slugs:
        log(f"  Sitemap nicht verfügbar -> nutze alten Cache ({len(cached_slugs)} Spiele).")
        return cached_slugs
    return []


# --------------------------------------------------------------------------- #
# Code-/Reward-Bereinigung
# --------------------------------------------------------------------------- #

CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_!@#$%^&*+=.\-]{2,39}$")
STOPWORDS = {
    "code", "codes", "reward", "rewards", "none", "n/a", "na", "tba", "tbd", "expired",
    "active", "working", "new", "description", "unknown", "redeem", "status", "source",
    "date", "name", "item", "items", "note", "notes", "update", "updates",
}
SPLIT_DASH_RE = re.compile(r"^\s*(\S{3,40})\s+(?:[-–—=]|->|→|:)\s*(.*)$")
SPLIT_COLON_RE = re.compile(r"^\s*([^\s:]{3,40}):\s*(.*)$")
SPLIT_PAREN_RE = re.compile(r"^\s*(\S{3,40})\s+\((.*)\)\s*$")


def clean_code(raw: str) -> Optional[str]:
    """Normalisiert einen Code-Kandidaten oder gibt None zurück, wenn er unplausibel ist."""
    s = (raw or "").strip().strip("\"'“”‘’`*[]()<>").strip().rstrip(".,;:").strip()
    if not s or re.search(r"\s", s):
        return None
    if not CODE_RE.match(s) or s.lower() in STOPWORDS:
        return None
    if not re.search(r"[A-Za-z]", s) and len(s) < 4:
        return None
    return s


def looks_like_code(s: str) -> bool:
    """Zusatzheuristik für Zeilen OHNE <strong>/<code>: verhindert 'Note: ...' & Co."""
    return bool(re.search(r"\d", s)) or s == s.upper() or bool(re.search(r"[A-Z]", s[1:]))


def clean_reward(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw or "").strip()
    s = re.sub(r"\(?\bexpired\b\)?", "", s, flags=re.I).strip()
    s = s.lstrip("-–—:|•= ").strip()
    return s[:120].rstrip()


# --------------------------------------------------------------------------- #
# Parser: "Expired"-Abschnitte aus Guide-/Wiki-Seiten holen
# --------------------------------------------------------------------------- #

EXPIRED_HEADING_RE = re.compile(
    r"\b(expired|inactive|non[- ]?working|not working|"
    r"no longer (?:work\w*|valid|active|available)|invalid|outdated|"
    r"old codes|past codes|previous codes)\b",
    re.I,
)
MIXED_HEADING_RE = re.compile(r"\b(active|working|valid)\b", re.I)


def is_expired_heading(text: str) -> bool:
    """'Expired Blox Fruits Codes' ja – 'Active & Expired Codes' nein (gemischt)."""
    t = text.lower()
    if not EXPIRED_HEADING_RE.search(t):
        return False
    return not MIXED_HEADING_RE.search(EXPIRED_HEADING_RE.sub(" ", t))


def heading_level(el) -> Optional[int]:
    name = el.name or ""
    if re.fullmatch(r"h[1-6]", name):
        return int(name[1])
    if name == "div" and "mw-heading" in (el.get("class") or []):  # neues Fandom/MediaWiki
        inner = el.find(re.compile(r"^h[1-6]$"))
        if inner is not None:
            return int(inner.name[1])
    return None


def parse_row(row) -> Optional[tuple[str, str]]:
    """Ein <li> oder <tr> -> (code, reward) oder None."""
    if row.name == "tr":
        if row.find("th") and not row.find("td"):
            return None  # Kopfzeile
        cells = row.find_all(["td", "th"])
        if not cells:
            return None
        marker = cells[0].find(["code", "strong", "b"])
        raw = (marker or cells[0]).get_text(" ", strip=True)
        code = clean_code(raw)
        reward = cells[1].get_text(" ", strip=True) if len(cells) > 1 else ""
        return (code, clean_reward(reward)) if code else None

    # <li>
    full = row.get_text(" ", strip=True)
    marker = row.find(["code", "strong", "b"])
    if marker is not None:
        raw = marker.get_text(" ", strip=True)
        code = clean_code(raw)
        if code:
            return code, clean_reward(full.replace(raw, "", 1))

    if re.fullmatch(r"\S{3,40}", full):
        code, reward = clean_code(full), ""
    else:
        code, reward = None, ""
        for pattern in (SPLIT_DASH_RE, SPLIT_COLON_RE, SPLIT_PAREN_RE):
            match = pattern.match(full)
            if match:
                code, reward = clean_code(match.group(1)), match.group(2)
                break
    if code and looks_like_code(code):
        return code, clean_reward(reward)
    return None


def extract_expired_codes(soup: BeautifulSoup) -> list[tuple[str, str]]:
    """Alle Codes aus Abschnitten, deren Überschrift auf 'expired' o. ä. hinweist."""
    found: list[tuple[str, str]] = []
    seen_rows: set[int] = set()

    for heading in soup.find_all(["h2", "h3", "h4"]):
        if not is_expired_heading(heading.get_text(" ", strip=True)):
            continue
        level = int(heading.name[1])
        parent = heading.parent
        start = parent if (parent is not None and heading_level(parent) is not None) else heading
        for sibling in start.find_next_siblings():
            sib_level = heading_level(sibling)
            if sib_level is not None and sib_level <= level:
                break  # nächster Abschnitt gleicher/höherer Ebene
            rows = [sibling] if sibling.name in ("li", "tr") else sibling.find_all(["li", "tr"])
            for row in rows:
                if id(row) in seen_rows:
                    continue
                seen_rows.add(id(row))
                parsed = parse_row(row)
                if parsed:
                    found.append(parsed)
                if len(found) >= MAX_CODES_PER_SOURCE:
                    return found
    return found


def base_slug(slug: str) -> str:
    s = re.sub(r"^roblox-", "", slug.lower())
    s = re.sub(r"-codes?$", "", s)
    return s or slug.lower()


def page_matches_game(soup: BeautifulSoup, slug: str) -> bool:
    """Schutz vor falschen/Soft-404-Seiten: Titel/H1 müssen zum Spiel passen."""
    ignore = {"the", "and", "roblox", "codes", "code"}
    tokens = [re.sub(r"[^a-z0-9]", "", t) for t in re.split(r"[-_]+", base_slug(slug))]
    tokens = [t for t in tokens if len(t) >= 3 and t not in ignore]
    if not tokens:
        return True
    parts = []
    if soup.title:
        parts.append(soup.title.get_text(" "))
    parts.extend(h1.get_text(" ") for h1 in soup.find_all("h1"))
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        parts.append(og["content"])
    haystack = re.sub(r"[^a-z0-9]", "", " ".join(parts).lower())
    hits = sum(1 for t in tokens if t in haystack)
    return hits / len(tokens) >= 0.6


def source_urls(slug: str) -> list[tuple[str, list[str]]]:
    """Kandidaten-URLs je Quelle (ohne kostenpflichtige Such-APIs, nur URL-Muster)."""
    s = base_slug(slug)
    flat = s.replace("-", "")
    fandom = list(dict.fromkeys([f"https://{flat}.fandom.com/wiki/Codes", f"https://{s}.fandom.com/wiki/Codes"]))
    return [
        ("Pro Game Guides", [
            f"https://www.progameguides.com/roblox/{s}-codes/",
            f"https://www.progameguides.com/roblox/roblox-{s}-codes/",
        ]),
        ("Beebom", [f"https://beebom.com/roblox-{s}-codes/"]),
        ("Pocket Tactics", [f"https://www.pockettactics.com/{s}/codes"]),
        ("Fandom Wiki", fandom),
    ]


# --------------------------------------------------------------------------- #
# Live-Seite: welche Codes sind aktuell AKTIV?
# --------------------------------------------------------------------------- #

def extract_active_text(html: str) -> str:
    """Sichtbarer Text der Live-Seite OHNE den Expired-Accordion."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    for fold in soup.select("details.expired-fold"):
        fold.decompose()
    return soup.get_text(" ")


def is_active_on_live_page(code: str, active_text: str) -> bool:
    pattern = r"(?<![A-Za-z0-9])" + re.escape(code) + r"(?![A-Za-z0-9])"
    return re.search(pattern, active_text, re.I) is not None


# --------------------------------------------------------------------------- #
# Pro-Spiel-Verarbeitung
# --------------------------------------------------------------------------- #

@dataclass
class Candidate:
    code: str
    reward: str
    source: str


@dataclass
class GameResult:
    status: str                       # ok | gone | live_error
    found: list[Candidate]            # nach Live-Abgleich, noch nicht gegen Bestand dedupliziert
    dropped_active: int = 0


def process_game(slug: str, http: Http, live_template: str) -> GameResult:
    live = http.get(live_template.format(slug=slug), respect_robots=False)
    if live.kind == "missing":
        return GameResult("gone", [])
    if live.kind != "ok":
        return GameResult("live_error", [])
    active_text = extract_active_text(live.text)

    candidates: dict[str, Candidate] = {}
    for source_name, urls in source_urls(slug):
        for url in urls:
            resp = http.get(url)
            if resp.kind != "ok":
                continue
            try:
                soup = BeautifulSoup(resp.text, "html.parser")
                if not page_matches_game(soup, slug):
                    continue  # falsche Seite -> nächste URL-Variante probieren
                rows = extract_expired_codes(soup)
            except Exception as exc:  # Parser-Fehler dürfen den Lauf nie stoppen
                log(f"    Parserfehler bei {url}: {exc}")
                continue
            for code, reward in rows:
                key = code.lower()
                existing = candidates.get(key)
                if existing is None:
                    candidates[key] = Candidate(code, reward, url)
                elif not existing.reward and reward:
                    existing.reward = reward
            break  # Quelle hat geliefert -> weitere Varianten dieser Quelle überspringen

    kept, dropped = [], 0
    for cand in candidates.values():
        if is_active_on_live_page(cand.code, active_text):
            dropped += 1
        else:
            kept.append(cand)
    return GameResult("ok", kept, dropped)


# --------------------------------------------------------------------------- #
# Merge (nur anhängen, nie löschen)
# --------------------------------------------------------------------------- #

def entry_code(entry: object) -> str:
    if isinstance(entry, dict):
        return str(entry.get("code", "")).strip().lower()
    return str(entry).strip().lower()


def merge_new_codes(store: dict, slug: str, found: list[Candidate], today: str) -> int:
    games = store.setdefault("games", {})
    existing = games.get(slug)
    if not isinstance(existing, list):
        existing = []
    known = {entry_code(e) for e in existing}
    additions = []
    for cand in found:
        key = cand.code.lower()
        if key in known:
            continue
        known.add(key)
        additions.append(
            {
                "code": cand.code,
                "reward": cand.reward,
                "source": cand.source,
                "foundAt": today,
            }
        )
    if additions:
        games[slug] = existing + additions
    return len(additions)


def verify_no_loss(before: dict, after: dict) -> None:
    """Selbsttest: jeder alte Eintrag steht unverändert an derselben Stelle."""
    for slug, old_entries in (before.get("games") or {}).items():
        new_entries = (after.get("games") or {}).get(slug)
        if not isinstance(new_entries, list) or new_entries[: len(old_entries)] != old_entries:
            raise RuntimeError(f"Merge-Verletzung bei '{slug}': Bestandseinträge wurden verändert!")


def count_codes(store: dict) -> tuple[int, int]:
    games = store.get("games") or {}
    return sum(len(v) for v in games.values() if isinstance(v, list)), len(games)


# --------------------------------------------------------------------------- #
# Fortschritts-State
# --------------------------------------------------------------------------- #

def load_state(path: Path) -> dict:
    try:
        raw = read_json(path)
    except ValueError as exc:
        log(f"WARNUNG: {exc} -> starte mit leerem State.")
        raw = None
    state = raw if isinstance(raw, dict) else {}
    state.setdefault("version", 1)
    state.setdefault("done", {})       # slug -> Datum der letzten erfolgreichen Prüfung
    state.setdefault("attempts", {})   # slug -> Fehlversuche (Live-Seite nicht erreichbar)
    return state


def select_pending(slugs: list[str], state: dict, today: str, refresh_days: int) -> list[str]:
    """Ungeprüfte Spiele zuerst (Sitemap-Reihenfolge), danach ggf. veraltete (älteste zuerst)."""
    done: dict = state["done"]
    fresh_slugs, stale = [], []
    today_dt = datetime.fromisoformat(today)
    for slug in slugs:
        checked = done.get(slug)
        if not checked:
            fresh_slugs.append(slug)
        elif refresh_days > 0:
            try:
                if (today_dt - datetime.fromisoformat(checked)).days >= refresh_days:
                    stale.append((checked, slug))
            except ValueError:
                stale.append(("0000-00-00", slug))
    stale.sort()
    return fresh_slugs + [slug for _, slug in stale]


# --------------------------------------------------------------------------- #
# CLI / main
# --------------------------------------------------------------------------- #

def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("muss >= 1 sein")
    return number


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Backfill abgelaufener Roblox-Codes (nur anhängen, nie löschen).")
    p.add_argument("--batch-size", type=positive_int, default=50, help="Spiele pro Lauf (Standard: 50)")
    p.add_argument("--slug", default="", help="Einzelne(r) Slug(s), kommagetrennt; ignoriert den Batch-Fortschritt")
    p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR), help="Datenordner (Standard: <repo>/data)")
    p.add_argument("--live-url", default=LIVE_URL_TEMPLATE, help="Live-Seiten-Template mit {slug}")
    p.add_argument("--max-minutes", type=float, default=45.0, help="Zeitbudget; danach wird sauber beendet")
    p.add_argument("--min-delay", type=float, default=1.0, help="Mindestpause zwischen Requests (Sek.)")
    p.add_argument("--max-delay", type=float, default=2.0, help="Maximalpause zwischen Requests (Sek.)")
    p.add_argument("--refresh-slugs", action="store_true", help="Sitemap erzwingen (Cache ignorieren)")
    p.add_argument("--refresh-after-days", type=int, default=0,
                   help="Spiele nach N Tagen erneut prüfen (0 = nie, Standard)")
    p.add_argument("--restart", action="store_true", help="Fortschritt zurücksetzen (Codes bleiben erhalten)")
    p.add_argument("--dry-run", action="store_true", help="Nichts auf die Platte schreiben")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    data_dir = Path(args.data_dir)
    expired_path = data_dir / "expired-codes.json"
    state_path = data_dir / "expired-backfill-state.json"
    slugs_path = data_dir / "games-slugs.json"

    now = utc_now()
    today = now.strftime("%Y-%m-%d")
    http = Http(args.min_delay, args.max_delay)

    # --- Bestehende Codes laden: defekte Datei => Abbruch, niemals überschreiben ---
    try:
        raw_store = read_json(expired_path)
    except ValueError as exc:
        log(f"FEHLER: {exc}\nAbbruch, um bestehende Codes nicht zu gefährden.")
        return 1
    if raw_store is not None and not isinstance(raw_store, dict):
        log(f"FEHLER: {expired_path} hat nicht das erwartete Format (Objekt).\n"
            "Abbruch, um bestehende Codes nicht zu gefährden.")
        return 1
    store: dict = raw_store if isinstance(raw_store, dict) else {"updatedAt": None, "games": {}}
    if not isinstance(store.get("games"), dict):
        store["games"] = {}
    baseline = copy.deepcopy(store)
    store_existed = expired_path.exists()

    state = load_state(state_path)
    if args.restart:
        state["done"], state["attempts"] = {}, {}

    # --- Welche Spiele sind dran? ---
    if args.slug.strip():
        batch = [s.strip() for s in args.slug.split(",") if s.strip()]
        invalid = [s for s in batch if not SLUG_RE.match(s)]
        if invalid:
            log(f"FEHLER: ungültige Slugs: {invalid}")
            return 1
        try:
            cached = read_json(slugs_path)
        except ValueError:
            cached = None
        catalogue = [s for s in (cached or {}).get("slugs", []) if isinstance(s, str)] if isinstance(cached, dict) else []
    else:
        catalogue = load_catalogue(http, slugs_path, args.refresh_slugs)
        if not catalogue:
            log("FEHLER: Keine Slugs verfügbar (Sitemap nicht erreichbar und kein Cache).")
            return 1
        batch = select_pending(catalogue, state, today, args.refresh_after_days)[: args.batch_size]

    if not batch:
        log("Nichts zu tun: alle Spiele sind bereits geprüft.")

    # --- Verarbeitung ---
    deadline = time.monotonic() + args.max_minutes * 60
    checked = gone = live_errors = new_total = games_with_new = 0
    since_save = 0

    def persist() -> None:
        verify_no_loss(baseline, store)
        if args.dry_run:
            return
        state["lastRun"] = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
        if store != baseline or not store_existed:
            if not store.get("updatedAt"):
                store["updatedAt"] = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
            write_json(expired_path, store)
        write_json(state_path, state)

    try:
        for index, slug in enumerate(batch, start=1):
            if time.monotonic() > deadline:
                log(f"Zeitbudget ({args.max_minutes:g} Min.) erreicht -> beende sauber, Rest folgt im nächsten Lauf.")
                break
            try:
                result = process_game(slug, http, args.live_url)
            except Exception as exc:  # absolute Sicherheitsleine: ein Spiel darf nie den Lauf killen
                log(f"[{index}/{len(batch)}] {slug}: unerwarteter Fehler ({exc}) -> übersprungen")
                result = GameResult("live_error", [])

            if result.status == "live_error":
                live_errors += 1
                attempts = int(state["attempts"].get(slug, 0)) + 1
                state["attempts"][slug] = attempts
                if attempts >= MAX_LIVE_ATTEMPTS:
                    state["done"][slug] = today
                    state["attempts"].pop(slug, None)
                    log(f"[{index}/{len(batch)}] {slug}: Live-Seite {attempts}x nicht erreichbar -> aufgegeben")
                else:
                    log(f"[{index}/{len(batch)}] {slug}: Live-Seite nicht erreichbar (Versuch {attempts}/{MAX_LIVE_ATTEMPTS})")
            else:
                checked += 1
                state["done"][slug] = today
                state["attempts"].pop(slug, None)
                if result.status == "gone":
                    gone += 1
                    log(f"[{index}/{len(batch)}] {slug}: Live-Seite existiert nicht mehr (404) -> übersprungen")
                else:
                    added = merge_new_codes(store, slug, result.found, today)
                    if added:
                        new_total += added
                        games_with_new += 1
                        store["updatedAt"] = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
                    log(
                        f"[{index}/{len(batch)}] {slug}: {len(result.found)} Kandidaten, "
                        f"{result.dropped_active} als aktiv verworfen, {added} neu"
                    )

            since_save += 1
            if since_save >= SAVE_EVERY_N_GAMES:
                persist()
                since_save = 0
    finally:
        persist()  # auch bei Abbruch/Fehler: Fortschritt sichern

    # --- Statistik ---
    total_codes, total_games = count_codes(store)
    remaining = len(select_pending(catalogue, state, today, args.refresh_after_days)) if catalogue else 0
    lines = [
        "=== Backfill-Statistik ===",
        f"Geprüfte Spiele (dieser Lauf): {checked}"
        + (f"  (davon {gone} ohne Live-Seite)" if gone else ""),
        f"Live-Seite nicht erreichbar (wird erneut versucht): {live_errors}",
        f"Neu gefundene Expired-Codes: {new_total} (in {games_with_new} Spielen)",
        f"Gesamtstand: {total_codes} Expired-Codes in {total_games} Spielen",
        f"Verbleibende Spiele: {remaining} von {len(catalogue)}" if catalogue else "Verbleibende Spiele: unbekannt",
        f"HTTP-Requests: {http.request_count}" + ("  [DRY-RUN: nichts gespeichert]" if args.dry_run else ""),
    ]
    log("\n" + "\n".join(lines))

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        try:
            with open(summary_file, "a", encoding="utf-8") as fh:
                fh.write("### Expired-Codes-Backfill\n\n" + "\n".join(f"- {l}" for l in lines[1:]) + "\n")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
