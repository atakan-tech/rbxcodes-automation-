#!/usr/bin/env python3
"""Reichert data/game-metadata.json mit echten Roblox-Spieldaten an.

Quelle: offizielle öffentliche Roblox-API  https://games.roblox.com/v1/games?universeIds=...
Eingabe: data/games-slugs.json  (Liste der Slugs: {updatedAt, count, slugs:[...]})
Slug -> Universe-ID: data/registry-slugs.json ({universeId: slug}, alle 3.216 Spiele),
                     Fallback config/games-catalog.json ({games:[{slug, universeId, ...}]})
Ausgabe: data/game-metadata.json  (idempotent: bestehende Einträge bleiben erhalten,
         werden nur bei echten Änderungen aktualisiert; nichts wird erfunden)

Nur Python-Standardbibliothek (läuft in GitHub Actions ohne pip install).

Beispiel:
    python scripts/enrich_game_metadata.py --batch-size 100 --pause 1.0
    python scripts/enrich_game_metadata.py --only blox-fruits,fisch,rivals --out /tmp/sample.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_URL = "https://games.roblox.com/v1/games"
USER_AGENT = "rbxcodes-metadata-enricher/1.0 (+https://rbxcodes.online)"

# ---------------------------------------------------------------- Textbereinigung
ABBR = {
    "bzw", "ca", "inkl", "nr", "etc", "usw", "vgl", "ggf", "evtl", "max", "min", "ggfs",
    "sog", "bsp", "tel", "str", "dr", "prof", "hr", "fr", "mr", "mrs", "ms", "st", "vs",
    "approx", "incl", "no", "nos", "inc", "co", "ltd", "jr", "sr", "sra", "vol", "aprox",
    "dept", "cf", "al",
}
ABBR_MAY_END = {"etc", "usw", "inc", "ltd", "co", "al"}

JUNK = [re.compile(p, re.I) for p in (
    r"\bexploit", r"\bhack(s|er|ers|ing)?\b", r"\bcheat(s|er|ers|ing)?\b",
    r"\b(perma(nent(ly)?)?|instant)\s*-?\s*ban", r"\bwill\s+(result\s+in\s+)?(a\s+)?(be\s+)?(banned|ban)\b",
    r"\bban(ned)?\s+(for|from)\b",
    r"\bcredits?\s*(to|:|go(es)?\s+to|for)\b", r"\bcredit\s*:", r"\bthanks?\s+to\b",
    r"\b(clothing|ugc|model|music|sfx|icons?)\s+(by|credits?)\b",
    r"\b(like|fav(ou?rite)?)\s*(&|and|\+|,|/)\s*(fav(ou?rite)?|like|follow|join)",
    r"\bdon'?t\s+forget\s+to\s+(like|fav|follow|join)",
    r"\b(join|follow|visit|check\s+out)\s+(our|the|my|us)\b[^.]*\b(group|discord|community|server|twitter|youtube|channel)",
    r"\b(discord|twitter|youtube|tiktok|patreon)\b[^.]*\b(link|invite|server|join)",
    r"\bdiscord\.(gg|com)\b", r"\b(copyright|all\s+rights\s+reserved|not\s+affiliated\s+with|trademark)\b",
    r"\bgebannt\b", r"\bgruppe\s+beitreten\b", r"\b(unete|únete|síguenos|siguenos)\b",
    r"\bbaneo\s+permanente\b", r"\b(rejoins|rejoignez|abonne-toi)\b", r"\bbannissement\b",
    r"\b(junte-se|siga-nos)\b", r"\bbanimento\b", r"\b(katıl|takip\s+et)\b",
)]
URL_RE = re.compile(r"https?://\S+", re.I)
TAG_RE = re.compile(r"<[^>]*>")
LEAD_JUNK_RE = re.compile(r"^[^\w]+", re.U)


def is_junk(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if re.fullmatch(r"(https?://|www\.)\S+", t, re.I):
        return True
    if not re.search(r"\w", t, re.U):
        return True
    return any(p.search(t) for p in JUNK)


def is_sentence_end(text: str, i: int) -> bool:
    ch = text[i]
    if ch in "!?。！？":
        return True
    if ch != ".":
        return False
    nxt = text[i + 1] if i + 1 < len(text) else ""
    if nxt and not nxt.isspace():
        return False
    before = text[:i]
    m = re.search(r"[\w][\w.'’-]*$", before, re.U)
    tok = m.group(0) if m else ""
    after = text[i + 1:].lstrip()
    nch = after[:1]
    next_lower = bool(nch) and nch.islower()
    if re.fullmatch(r"\d{1,2}", tok):                     # Ordnungszahl/Datum: "15."
        return False
    if re.fullmatch(r"v?\d+(\.\d+)+", tok, re.I):         # Version/Datum: v1.2 / 15.12.2024
        return bool(nch) and not next_lower and not nch.isdigit()
    if re.fullmatch(r"\d+", tok):
        return not next_lower
    if len(tok) == 1 and tok.isalpha():                   # "z. B.", Initialen
        if tok.islower():
            return False
        return bool(nch) and not next_lower and not re.search(r"\b\w\.\s*$", before[:-1])
    if re.fullmatch(r"(\w\.)+\w", tok, re.U):             # "u.a", "d.h"
        return False
    low = tok.lower().replace(".", "")
    if low in ABBR:
        return low in ABBR_MAY_END and bool(nch) and not next_lower
    if next_lower:
        return False
    return True


def split_sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", text or "").strip()
    out, start, i = [], 0, 0
    while i < len(clean):
        if clean[i] in ".!?。！？":
            j = i
            while j + 1 < len(clean) and clean[j + 1] in ".!?\"'”’)]":
                j += 1
            if is_sentence_end(clean, j) or (j > i and is_sentence_end(clean, i)):
                part = clean[start:j + 1].strip()
                if part:
                    out.append(part)
                start = j + 1
                i = j
        i += 1
    rest = clean[start:].strip()
    if rest:
        out.append(rest)
    return out


def word_cut(text: str, limit: int) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if len(clean) <= limit:
        return clean
    cut = clean[: limit - 1]
    if clean[limit - 1:limit] and not clean[limit - 1:limit].isspace():
        sp = cut.rfind(" ")
        if sp > limit * 0.5:
            cut = cut[:sp]
    cut = re.sub(r"[\s,;:–—\-]+$", "", cut)
    return (cut or clean[: limit - 1]) + "…"


def clean_description(raw: str | None, limit: int = 200) -> str:
    """Entfernt Boilerplate und liefert den ersten echten Satz (max. ~limit Zeichen)."""
    if not raw:
        return ""
    lines = [URL_RE.sub(" ", ln).strip() for ln in TAG_RE.sub(" ", str(raw)).splitlines()]
    kept: list[str] = []
    for ln in lines:
        ln = re.sub(r"[ \t]+", " ", ln)
        if not ln or not re.search(r"\w", ln, re.U):
            continue
        for sentence in split_sentences(LEAD_JUNK_RE.sub("", ln).strip()):
            sentence = LEAD_JUNK_RE.sub("", sentence).strip()
            if len(sentence) < 12 or not re.search(r"[^\W\d_]{3}", sentence, re.U):
                continue
            if is_junk(sentence):
                continue
            kept.append(sentence)
            if len(" ".join(kept)) >= 140:
                break
        if len(" ".join(kept)) >= 140:
            break
    if not kept:
        return ""
    text = ""
    for sentence in kept:
        nxt = f"{text} {sentence}".strip()
        if len(nxt) > limit:
            break
        text = nxt
    return text or word_cut(kept[0], limit)


# ---------------------------------------------------------------- Ein-/Ausgabe
def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# Metadaten-Schlüssel in data/games-slugs.json ({updatedAt, count, slugs:[...]}) – niemals Spiele/IDs.
META_KEYS = {"updatedAt", "updated_at", "count", "total", "generatedAt", "version"}


def _slug_of(value) -> str | None:
    if isinstance(value, str) and SLUG_RE.match(value.strip()):
        return value.strip()
    if isinstance(value, dict):
        for name in ("slug", "gameSlug"):
            s = value.get(name)
            if isinstance(s, str) and s.strip():
                return s.strip()
    return None


def _uid_of(value) -> int | None:
    if isinstance(value, dict):
        for name in ("universeId", "universe_id", "universe"):
            uid = _int(value.get(name))
            if uid and uid > 0:
                return uid
        return None
    if isinstance(value, bool) or isinstance(value, str):
        return None                                # Strings sind Slugs (z. B. "3008", "7"), nie IDs
    uid = _int(value)
    return uid if uid and uid > 0 else None


def load_slug_list(path: Path) -> tuple[list[str], dict[str, int]]:
    """Liest die Spiel-Liste. Liefert (Slugs in Reihenfolge, bereits bekannte slug->universeId).

    Unterstützte Formate:
      {"updatedAt": ..., "count": N, "slugs": ["blox-fruits", ...]}   (data/games-slugs.json)
      ["blox-fruits", ...]  |  [{"slug": "x", "universeId": 123}, ...]
      {"games": [...]}  |  {"x": 123}  |  {"x": {"universeId": 123}}  |  {"123": "x"}
    "count": 3216 o. Ä. wird NIE als Universe-ID interpretiert."""
    data = json.loads(path.read_text(encoding="utf-8"))
    order: list[str] = []
    known: dict[str, int] = {}

    def add(slug: str | None, uid: int | None = None) -> None:
        if not slug:
            return
        if slug not in known and slug not in order:
            order.append(slug)
        if uid and slug not in known:
            known[slug] = uid

    if isinstance(data, dict) and isinstance(data.get("slugs"), list):
        items: object = data["slugs"]
    elif isinstance(data, dict) and isinstance(data.get("games"), (list, dict)):
        items = data["games"]
    else:
        items = data

    if isinstance(items, list):
        for v in items:
            add(_slug_of(v), _uid_of(v))
    elif isinstance(items, dict):
        for k, v in items.items():
            key = str(k)
            if key in META_KEYS:
                continue
            if key.isdigit():                      # registry-Format {"<universeId>": "<slug>"}
                add(_slug_of(v), int(key))
            elif isinstance(v, str) and v.isdigit() and not key.isdigit():
                add(key, int(v))                   # {"<slug>": "<universeId>"}
            else:
                add(_slug_of(v) or (key if SLUG_RE.match(key) else None), _uid_of(v))
    return order, known


def load_registry(path: Path) -> dict[str, int]:
    """Liest eine Slug<->Universe-Zuordnung: {"<universeId>": "<slug>"}, {"<slug>": <universeId>},
    {"games": [{"slug", "universeId"}]} (config/games-catalog.json) oder eine Liste davon."""
    if not path.exists():
        return {}
    _, known = load_slug_list(path)
    return known


def resolve_games(slugs_path: Path, registries: list[Path]) -> tuple[list[dict], list[str], dict[str, int]]:
    """Ordnet jedem Slug seine echte Roblox-Universe-ID zu. Keine erfundenen IDs."""
    order, known = load_slug_list(slugs_path)
    maps = [(str(p), load_registry(p)) for p in registries]
    games, unresolved, source_count = [], [], {}
    used: dict[int, str] = {}
    for slug in order:
        uid, src = known.get(slug), str(slugs_path)
        if not uid:
            for name, m in maps:
                if m.get(slug):
                    uid, src = m[slug], name
                    break
        if not uid:
            unresolved.append(slug)
            continue
        if uid in used:                            # gleiche Universe unter anderem Slug -> erster gewinnt
            continue
        used[uid] = slug
        source_count[src] = source_count.get(src, 0) + 1
        games.append({"slug": slug, "universeId": uid})
    return games, unresolved, source_count


def fetch_batch(ids: list[int], retries: int, timeout: float) -> list[dict]:
    url = f"{API_URL}?{urllib.parse.urlencode({'universeIds': ','.join(map(str, ids))})}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    delay = 2.0
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                payload = json.loads(res.read().decode("utf-8"))
            return payload.get("data") or []
        except urllib.error.HTTPError as err:
            wait = delay
            if err.code == 429:
                wait = max(delay, float(err.headers.get("Retry-After") or 0) or delay * 2)
            elif err.code < 500:
                print(f"  HTTP {err.code} für Batch – übersprungen", file=sys.stderr)
                return []
            print(f"  HTTP {err.code}, Versuch {attempt}/{retries}, warte {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)
            delay *= 2
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            print(f"  Fehler {err!r}, Versuch {attempt}/{retries}, warte {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay *= 2
    return []


def build_entry(slug: str, game: dict) -> dict:
    creator = game.get("creator") or {}
    entry = {
        "slug": slug,
        "universeId": _int(game.get("id")),
        "rootPlaceId": _int(game.get("rootPlaceId")),
        "name": game.get("name") or None,
        "creator": {
            "id": _int(creator.get("id")),
            "name": creator.get("name") or None,
            "type": creator.get("type") or None,
            "verified": bool(creator.get("hasVerifiedBadge")),
        },
        "genre": game.get("genre") or None,
        "genreL1": game.get("genre_l1") or None,
        "genreL2": game.get("genre_l2") or None,
        "created": game.get("created") or None,
        "lastUpdated": game.get("updated") or None,
        "visits": _int(game.get("visits")),
        "favorites": _int(game.get("favoritedCount")),
        "description": clean_description(game.get("description")) or None,
    }
    return entry


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slugs", default="data/games-slugs.json")
    ap.add_argument("--registry", action="append", default=None,
                    help="Slug<->Universe-Zuordnung (mehrfach möglich, Reihenfolge = Priorität). "
                         "Standard: data/registry-slugs.json, dann config/games-catalog.json")
    ap.add_argument("--only", default="", help="Nur diese Slugs (kommagetrennt), z. B. blox-fruits,fisch,rivals")
    ap.add_argument("--out", default="data/game-metadata.json")
    ap.add_argument("--batch-size", type=int, default=100, help="Universe-IDs pro Request (API-Limit: 100)")
    ap.add_argument("--pause", type=float, default=1.0, help="Sekunden Pause zwischen Batches")
    ap.add_argument("--retries", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--limit", type=int, default=0, help="Nur die ersten N Spiele (Test)")
    args = ap.parse_args()

    slugs_path, out_path = Path(args.slugs), Path(args.out)
    if not slugs_path.exists():
        print(f"Eingabedatei fehlt: {slugs_path}", file=sys.stderr)
        return 1
    registries = [Path(p) for p in (args.registry or ["data/registry-slugs.json", "config/games-catalog.json"])]
    games, unresolved, sources = resolve_games(slugs_path, registries)
    if args.only.strip():
        wanted = [s.strip() for s in args.only.split(",") if s.strip()]
        by_slug = {g["slug"]: g for g in games}
        missing_only = [s for s in wanted if s not in by_slug]
        if missing_only:
            print(f"--only: keine Universe-ID für: {', '.join(missing_only)}", file=sys.stderr)
        games = [by_slug[s] for s in wanted if s in by_slug]
    if args.limit > 0:
        games = games[: args.limit]
    print("Universe-IDs aufgelöst: " + (", ".join(f"{n} aus {s}" for s, n in sources.items()) or "0")
          + (f"; {len(unresolved)} Slugs ohne Universe-ID" if unresolved else ""))
    if not games:
        print("Keine Spiele mit gültiger Universe-ID gefunden – Ausgabedatei bleibt unverändert. "
              "Fehlt die Zuordnung? Erwartet: data/registry-slugs.json oder config/games-catalog.json "
              "(oder --registry <datei>).", file=sys.stderr)
        return 1

    existing: dict[str, dict] = {}
    if out_path.exists():
        try:
            raw = json.loads(out_path.read_text(encoding="utf-8"))
            existing = raw.get("games", raw) if isinstance(raw, dict) else {}
        except json.JSONDecodeError:
            print("Warnung: bestehende game-metadata.json nicht lesbar, wird neu aufgebaut.", file=sys.stderr)

    by_uid = {g["universeId"]: g["slug"] for g in games}
    size = max(1, min(args.batch_size, 100))
    ids = list(by_uid)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated = added = unchanged = missing = 0

    for n in range(0, len(ids), size):
        batch = ids[n:n + size]
        print(f"Batch {n // size + 1}/{-(-len(ids) // size)}: {len(batch)} Spiele")
        results = fetch_batch(batch, args.retries, args.timeout)
        returned = set()
        for game in results:
            uid = _int(game.get("id"))
            slug = by_uid.get(uid)
            if not slug:
                continue
            returned.add(uid)
            entry = build_entry(slug, game)
            old = existing.get(slug)
            if old is not None:
                cmp_old = {k: v for k, v in old.items() if k != "fetchedAt"}
                # Beschreibung nicht mit None überschreiben, wenn die API nichts Brauchbares liefert
                if entry["description"] is None and cmp_old.get("description"):
                    entry["description"] = cmp_old["description"]
                if cmp_old == entry:
                    unchanged += 1
                    continue
                updated += 1
            else:
                added += 1
            entry["fetchedAt"] = now
            existing[slug] = entry
        missing += len(set(batch) - returned)
        if n + size < len(ids):
            time.sleep(max(0.0, args.pause))

    if not existing:
        print("Keine Metadaten erhalten – leere Ausgabedatei wird nicht geschrieben.", file=sys.stderr)
        return 1
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {"games": dict(sorted(existing.items()))}
    new_text = json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if not out_path.exists() or out_path.read_text(encoding="utf-8") != new_text:
        out_path.write_text(new_text, encoding="utf-8")
    print(f"Fertig: {added} neu, {updated} aktualisiert, {unchanged} unverändert, "
          f"{missing} von der API nicht geliefert (Altdaten bleiben erhalten).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
