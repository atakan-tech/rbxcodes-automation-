#!/usr/bin/env python3
"""scan_creators.py - Bio-Scanner für "RBX Partner auf YouTube".

Prüft für jeden Kanal in creators-watchlist.json, ob die Domain (Standard: rbxcodes.online)
in der YouTube-Bio oder in den Kanal-Links steht, und übergibt die Liste der freigeschalteten
Kanäle an den Worker (POST /api/creators/sync). Der Worker schaltet Kanäle frei bzw. ab und
erneuert die WebSub-Abos.

Nur Python-Standardbibliothek (kein pip install nötig).

Umgebungsvariablen:
  SCANNER_TOKEN   Bearer-Token für den Worker (GitHub-Secret CREATOR_SCANNER_TOKEN)
  RBX_SITE        Basis-URL des Workers, Standard: https://rbxcodes.online

Aufruf:
  python scan_creators.py                     # scannen und synchronisieren
  python scan_creators.py --dry-run           # nur scannen, nichts senden
  python scan_creators.py --watchlist pfad.json

Sicherheitsnetze:
  * Abruf-/Parse-Fehler gelten als "unbekannt": der bisherige Status bleibt erhalten.
  * Eine Abschaltung zählt nur, wenn die Kanalseite sicher gelesen wurde (Kanal-ID stimmt).
  * Würden auf einmal >= 3 Kanäle und mehr als die Hälfte der bisherigen abgeschaltet,
    wird abgebrochen (vermutlich hat YouTube sein Seitenformat geändert).
"""

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
CH_RE = re.compile(r"^UC[\w-]{22}$")
HANDLE_RE = re.compile(r"^@[\w.-]{1,60}$")
PAUSE_SECONDS = 1.5
MAX_SYNC_ROUNDS = 20


# --------------------------------------------------------------------------- HTTP

def http(url, data=None, headers=None, method=None, timeout=25):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


# ------------------------------------------------------------------- YouTube lesen

def about_url(entry):
    if entry.get("id"):
        return "https://www.youtube.com/channel/%s/about?hl=en" % entry["id"]
    return "https://www.youtube.com/%s/about?hl=en" % urllib.parse.quote(entry["handle"])


def extract_initial_data(page):
    m = re.search(r"ytInitialData\s*=\s*", page)
    if not m:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(page[m.end():])
        return obj
    except ValueError:
        return None


def find_key(node, key):
    """Erster Treffer für key im verschachtelten JSON (Tiefensuche)."""
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            if key in cur:
                return cur[key]
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return None


def collect_strings(node, out):
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            out.append(cur)
        elif isinstance(cur, dict):
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def domain_regex(domain):
    # keine Treffer für Subdomains, Fremd-TLDs (rbxcodes.online.evil.com) oder E-Mail-Adressen
    return re.compile(r"(?<![\w.@-])(?:https?://)?(?:www\.)?%s(?![\w-])(?!\.\w)" % re.escape(domain),
                      re.IGNORECASE)


def scan_channel(entry, rx):
    """Liefert (status, info). status: 'linked' | 'not_linked' | 'unknown'."""
    try:
        _, page = http(about_url(entry), headers={
            "User-Agent": UA,
            "Accept-Language": "en-US,en;q=0.9",
            "Cookie": "SOCS=CAI; CONSENT=YES+1",
        })
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return "unknown", {"error": "Abruf fehlgeschlagen: %s" % exc}

    data = extract_initial_data(page)
    if not isinstance(data, dict):
        return "unknown", {"error": "ytInitialData nicht lesbar (Consent-Seite oder Formatänderung)"}

    meta = find_key(data, "channelMetadataRenderer")
    if not isinstance(meta, dict) or not CH_RE.match(str(meta.get("externalId", ""))):
        return "unknown", {"error": "Kanal-Metadaten fehlen"}

    channel_id = meta["externalId"]
    if entry.get("id") and entry["id"] != channel_id:
        return "unknown", {"error": "Kanal-ID stimmt nicht überein"}

    texts = []
    collect_strings(data, texts)
    haystack = []
    for s in texts:
        s = html.unescape(s)
        haystack.append(s)
        if "%" in s:  # Weiterleitungslinks: youtube.com/redirect?q=https%3A%2F%2F...
            haystack.append(urllib.parse.unquote(s))
    linked = any(rx.search(s) for s in haystack)

    info = {"id": channel_id, "name": str(meta.get("title") or "").strip()}
    return ("linked" if linked else "not_linked"), info


# ------------------------------------------------------------------------- Worker

class Worker:
    def __init__(self, base, token):
        self.base = base.rstrip("/")
        self.token = token

    def call(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "Authorization": "Bearer " + self.token,
            "User-Agent": "rbxcodes-creator-scanner/1.0",
            "Accept": "application/json",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            _, text = http(self.base + path, data=data, headers=headers, method=method, timeout=40)
        except urllib.error.HTTPError as exc:
            raise RuntimeError("Worker antwortete mit HTTP %d auf %s %s" % (exc.code, method, path))
        return json.loads(text)

    def current(self):
        return self.call("GET", "/api/creators/sync").get("channels", [])

    def sync(self, channels):
        last = {}
        for i in range(MAX_SYNC_ROUNDS):
            last = self.call("POST", "/api/creators/sync", {"channels": channels})
            print("  Sync-Runde %d: verarbeitet=%s erfolgreich=%s fehlgeschlagen=%s offen=%s" % (
                i + 1, last.get("processed"), last.get("succeeded"), last.get("failed"), last.get("pending")))
            if not last.get("pending"):
                break
            if not last.get("processed"):
                print("  Kein Fortschritt - Abbruch der Runden.")
                break
            time.sleep(2)
        return last


# --------------------------------------------------------------------------- Main

def load_watchlist(path):
    with open(path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    domain = str(cfg.get("site_domain") or "rbxcodes.online").strip().lower()
    entries = []
    for raw in cfg.get("channels", []):
        e = {}
        if raw.get("id"):
            if not CH_RE.match(raw["id"]):
                print("Übersprungen (ungültige Kanal-ID): %r" % raw.get("id"))
                continue
            e["id"] = raw["id"]
        if raw.get("handle"):
            h = raw["handle"] if raw["handle"].startswith("@") else "@" + raw["handle"]
            if not HANDLE_RE.match(h):
                print("Übersprungen (ungültiger Handle): %r" % raw.get("handle"))
                continue
            e["handle"] = h
        if not e:
            print("Übersprungen (weder id noch handle): %r" % raw)
            continue
        e["name"] = str(raw.get("name") or "").strip()
        entries.append(e)
    return domain, entries


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watchlist", default="creators-watchlist.json")
    ap.add_argument("--dry-run", action="store_true", help="nur scannen, nichts an den Worker senden")
    args = ap.parse_args()

    domain, entries = load_watchlist(args.watchlist)
    rx = domain_regex(domain)
    token = os.environ.get("SCANNER_TOKEN", "").strip()
    base = os.environ.get("RBX_SITE", "https://rbxcodes.online")

    if not args.dry_run and not token:
        print("SCANNER_TOKEN fehlt (GitHub-Secret CREATOR_SCANNER_TOKEN). Nutze --dry-run zum Testen.")
        return 1

    worker = Worker(base, token) if token else None
    prev = []
    if worker:
        try:
            prev = worker.current()
        except Exception as exc:  # noqa: BLE001
            print("Konnte aktuelle Freischaltungen nicht laden: %s" % exc)
            return 1
    prev_by_id = {c["id"]: c for c in prev}
    prev_by_handle = {c["handle"].lower(): c for c in prev if c.get("handle")}

    print("Scanne %d Kanal/Kanäle auf %s ..." % (len(entries), domain))
    approved, lines = {}, []
    newly_removed = 0

    for idx, entry in enumerate(entries):
        if idx:
            time.sleep(PAUSE_SECONDS)
        label = entry.get("id") or entry.get("handle")
        status, info = scan_channel(entry, rx)

        known = prev_by_id.get(entry.get("id", "")) or prev_by_handle.get(entry.get("handle", "").lower())

        if status == "linked":
            cid = info["id"]
            approved[cid] = {
                "id": cid,
                "name": info.get("name") or entry.get("name") or "",
                **({"handle": entry["handle"]} if entry.get("handle") else {}),
            }
            lines.append("FREI    %s (%s)" % (label, approved[cid]["name"] or cid))
        elif status == "not_linked":
            if known:
                newly_removed += 1
            lines.append("AB      %s - %s nicht in Bio/Links gefunden" % (label, domain))
        else:
            if known:
                approved[known["id"]] = known
                lines.append("BEHALTEN %s - unbekannt (%s), bisheriger Status bleibt" % (label, info.get("error")))
            else:
                lines.append("OFFEN   %s - unbekannt (%s)" % (label, info.get("error")))

    for line in lines:
        print(line)

    if newly_removed >= 3 and newly_removed > len(prev) / 2:
        print("ABBRUCH: %d von %d Kanälen würden auf einmal abgeschaltet. Vermutlich Formatänderung "
              "bei YouTube - es wird nichts geändert." % (newly_removed, len(prev)))
        return 1

    final = sorted(approved.values(), key=lambda c: c["id"])
    print("Freigeschaltet: %d" % len(final))

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Creator-Scan\n\n```\n%s\n```\n\nFreigeschaltet: **%d**\n" % ("\n".join(lines), len(final)))

    if args.dry_run:
        print("Dry-Run: es wird nichts gesendet.")
        return 0

    try:
        result = worker.sync(final)
    except Exception as exc:  # noqa: BLE001
        print("Sync fehlgeschlagen: %s" % exc)
        return 1
    if result.get("pending"):
        print("Hinweis: %s Aufgabe(n) noch offen, sie werden beim nächsten Lauf erledigt." % result["pending"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
