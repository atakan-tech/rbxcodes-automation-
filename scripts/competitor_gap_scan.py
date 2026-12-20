#!/usr/bin/env python3
"""Monthly competitor gap scan for rbxcodes.online.

Scrapes 2-3 major Roblox code sites with the Firecrawl REST API (/v1/scrape,
links format, ~1 credit per page), extracts the game names/slugs they list,
and compares them with rbxcodes.online's live game list:
  - all /codes/<slug> links on the paginated hub /game-codes
  - EN game URLs in /sitemap/games/1.xml
Games not matched by slug are probed directly (GET /codes/<slug>, plus the
slug without a trailing random 4-char suffix) and by name similarity, so
games that exist under a slightly different slug are not reported as gaps.

Output: reports/competitor-gap-latest.md and reports/competitor-gap-latest.json
Env: FIRECRAWL_API_KEY (required), FIRECRAWL_MAX_CREDITS (default 5).
Offline/testing: --links-json file.json (saved Firecrawl links) skips the API.
Stdlib only.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HOST = "https://rbxcodes.online"
UA = "rbxcodes-gap-scan/1.0 (+https://rbxcodes.online)"
COMPETITORS = [
    {"name": "robloxden.com", "url": "https://robloxden.com/game-codes"},
    {"name": "progameguides.com", "url": "https://progameguides.com/roblox/"},
    {"name": "beebom.com", "url": "https://beebom.com/tag/roblox-codes/"},
]
FIRECRAWL = "https://api.firecrawl.dev/v1/scrape"


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"user-agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.geturl(), res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, url, ""
    except Exception:
        return 0, url, ""


def status_of(url):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    op = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers={"user-agent": UA}, method="GET")
    try:
        with op.open(req, timeout=30) as res:
            return res.status, res.headers.get("location", "")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("location", "") if e.headers else ""
    except Exception:
        return 0, ""


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def strip_rand(slug):
    """robloxden appends random 4-char ids to some slugs (e.g. huss-valley-3v9n)."""
    m = re.match(r"^(.+)-([a-z0-9]{4})$", slug)
    if m and (re.search(r"\d", m.group(2)) or len(set(m.group(2)) - set("aeiou")) >= 4):
        return m.group(1)
    return slug


def slugify(name):
    s = name.lower().replace("&", " and ").replace("+", " ")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def own_slugs():
    slugs = set()
    st, _, xml = fetch(f"{HOST}/sitemap.xml")
    children = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml) if "<sitemapindex" in xml else [f"{HOST}/sitemap.xml"]
    for c in children:
        st, _, cx = fetch(c)
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", cx):
            m = re.match(r"https://rbxcodes\.online/codes/([a-z0-9\-]+)$", loc)
            if m:
                slugs.add(m.group(1))
    sitemap_count = len(slugs)
    page, empty = 1, 0
    while page <= 150:
        st, _, html = fetch(f"{HOST}/game-codes?page={page}" if page > 1 else f"{HOST}/game-codes")
        found = set(h.strip("/") for h in re.findall(r'href="/codes/([^"#?]+)', html))
        new = found - slugs
        slugs |= found
        # pages past the end repeat an earlier page -> stop after 2 pages without new slugs
        empty = empty + 1 if not new else 0
        if st != 200 or empty >= 2:
            break
        page += 1
    return slugs, sitemap_count, page


def firecrawl_links(url, key):
    body = json.dumps({"url": url, "formats": ["links"]}).encode()
    req = urllib.request.Request(FIRECRAWL, data=body, method="POST", headers={
        "authorization": "Bearer " + key, "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as res:
            data = json.loads(res.read().decode())
    except urllib.error.HTTPError as e:
        return None, "HTTP %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:200])
    except Exception as e:
        return None, str(e)
    d = data.get("data") or {}
    links = d.get("links") or []
    meta = d.get("metadata") or {}
    title = str(meta.get("title") or meta.get("ogTitle") or "")
    if "not found" in title.lower() or str(meta.get("statusCode", 200)).startswith("4"):
        return None, "page not found (%s)" % title
    return links, None



def direct_http_links(url):
    st, _, html = fetch(url, timeout=30)
    if st != 200 or not html:
        return None, f"direct HTTP {st}"
    links = []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, flags=re.I | re.S):
        href = m.group(1).strip()
        text = re.sub(r"<[^>]+>", " ", m.group(2))
        if href.startswith("/"):
            from urllib.parse import urljoin
            href = urljoin(url, href)
        if href.startswith("http"):
            links.append({"url": href, "text": text})
    return links, None


def clean_name(text, slug):
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"^roblox\s+", "", t, flags=re.I)
    t = re.sub(r"\s+(\(|\[|—|–|\|).*$", "", t)  # drop "(December 2026)", "[UPD]" ...
    t = re.sub(r"\s+codes?$", "", t, flags=re.I).strip()
    if not t or len(t) > 80:
        t = slug.replace("-", " ").title()
    return t


def extract_games(source, links):
    """Return ordered list of (slug, name, url)."""
    out, seen = [], set()
    for l in links:
        if isinstance(l, dict):
            url, text = l.get("url", ""), l.get("text", "")
        else:
            url, text = str(l), ""
        slug = None
        if source == "robloxden.com":
            m = re.match(r"https?://(www\.)?robloxden\.com/game-codes/([a-z0-9\-]+)/?$", url)
            if m and m.group(2) not in ("genres", "page"):
                slug = m.group(2)
        elif source == "progameguides.com":
            m = re.match(r"https?://(www\.)?progameguides\.com/roblox/(?:roblox-)?([a-z0-9\-]+)-codes/?$", url)
            if m and not m.group(2).startswith("promo"):
                slug = m.group(2)
        elif source == "beebom.com":
            m = re.match(r"https?://(www\.)?beebom\.com/(?:roblox-)?([a-z0-9\-]+)-codes/?$", url)
            if m and not m.group(2).startswith("roblox"):
                slug = m.group(2)
        if not slug or slug in seen:
            continue
        seen.add(slug)
        out.append((slug, clean_name(text, slug), url))
    return out


def build_index(ours):
    idx = {}
    for s in ours:
        idx.setdefault(norm(s), s)
    return idx


def match_local(slug, name, ours, idx):
    cands = [slug, strip_rand(slug), slugify(name)]
    for c in cands:
        if c in ours:
            return c, "slug"
        if norm(c) in idx:
            return idx[norm(c)], "slug-normalized"
    for c in cands:
        n = norm(c)
        if len(n) < 5:
            continue
        hits = [s for k, s in idx.items() if k.startswith(n)]
        if not hits and len(n) >= 8:
            # our slug may carry a prefix/suffix, e.g. a-dusty-trip, upd-3-perfect-driveway
            hits = [s for k, s in idx.items() if n in k]
        if not hits and len(n) >= 10:
            # competitor slug longer than ours, e.g. anime-dimensions-simulator -> anime-dimensions
            hits = [s for k, s in idx.items() if len(k) >= 8 and k in n]
        if hits:
            return sorted(hits, key=len)[0], "name-similar"
    return None, None


def probe(slug, name):
    for c in dict.fromkeys([slug, strip_rand(slug), slugify(name)]):
        if not c:
            continue
        st, loc = status_of(f"{HOST}/codes/{c}")
        if st == 200:
            return c, "live-200"
        if st in (301, 302, 308) and "/codes/" in loc:
            return loc.rstrip("/").rsplit("/", 1)[-1], "live-redirect"
        time.sleep(0.05)
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--links-json", nargs="*", default=None,
                    help="offline: saved Firecrawl results (one per competitor, same order)")
    ap.add_argument("--out-dir", default="reports")
    ap.add_argument("--no-probe", action="store_true")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    key = os.environ.get("FIRECRAWL_API_KEY", "")
    max_credits = int(os.environ.get("FIRECRAWL_MAX_CREDITS", "5"))
    sources, credits = [], 0
    competitor_games = {}
    for i, comp in enumerate(COMPETITORS):
        if a.links_json is not None:
            if i >= len(a.links_json):
                continue
            saved = json.load(open(a.links_json[i]))
            links = saved.get("linksWithText") or saved.get("links") or (saved.get("data") or {}).get("links") or []
            err = saved.get("_error")
            credits += int(saved.get("_credits", 0))
        else:
            if not key:
                links, err = direct_http_links(comp["url"])
            elif credits >= max_credits:
                sources.append({"source": comp["name"], "url": comp["url"], "error": "credit budget reached"})
                continue
            else:
                links, err = firecrawl_links(comp["url"], key)
                credits += 1
                if err and not links:
                    links, err = direct_http_links(comp["url"])
        games = extract_games(comp["name"], links or [])
        sources.append({"source": comp["name"], "url": comp["url"], "games_found": len(games), "error": err})
        for rank, (slug, name, url) in enumerate(games):
            g = competitor_games.setdefault(norm(slug), {"slug": slug, "name": name, "sources": [], "best_rank": rank, "urls": []})
            g["sources"].append(comp["name"])
            g["urls"].append(url)
            g["best_rank"] = min(g["best_rank"], rank)

    ours, sitemap_count, pages = own_slugs()
    idx = build_index(ours)
    present, unmatched = 0, []
    for k, g in competitor_games.items():
        m, how = match_local(g["slug"], g["name"], ours, idx)
        if m:
            present += 1
        else:
            unmatched.append(g)
    missing = []
    if not a.no_probe and unmatched:
        with ThreadPoolExecutor(6) as ex:
            res = list(ex.map(lambda g: probe(g["slug"], g["name"]), unmatched))
        for g, (m, how) in zip(unmatched, res):
            if m:
                present += 1
            else:
                missing.append(g)
    else:
        missing = unmatched
    # trending first: listed by more competitors, then earlier position on the competitor page
    missing.sort(key=lambda g: (-len(set(g["sources"])), g["best_rank"]))

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    report = {
        "generated": now,
        "firecrawl_credits_used": credits,
        "sources": sources,
        "own_games": {"total": len(ours), "from_sitemap_en": sitemap_count, "hub_pages_checked": pages},
        "competitor_games_total": len(competitor_games),
        "present_on_rbxcodes": present,
        "missing_count": len(missing),
        "missing": [{"name": g["name"], "competitor_slug": g["slug"], "sources": sorted(set(g["sources"])),
                     "competitor_urls": g["urls"]} for g in missing],
    }
    if a.note:
        report["note"] = a.note
    os.makedirs(a.out_dir, exist_ok=True)
    with open(os.path.join(a.out_dir, "competitor-gap-latest.json"), "w") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
        f.write("\n")
    lines = [
        "# Competitor Gap Scan – rbxcodes.online",
        "",
        "Stand: %s · Firecrawl-Credits: %s" % (now, credits),
        "",
        "## Quellen",
        "",
        "| Quelle | URL | Spiele erkannt | Fehler |",
        "|---|---|---|---|",
    ]
    for s in sources:
        lines.append("| %s | %s | %s | %s |" % (s["source"], s["url"], s.get("games_found", 0), s.get("error") or "–"))
    lines += [
        "",
        "## Abgleich",
        "",
        "- Eigene Spiele (Hub /game-codes + Sitemap): **%d**" % len(ours),
        "- Spiele bei der Konkurrenz (dedupliziert): **%d**" % len(competitor_games),
        "- Davon bei uns vorhanden: **%d**" % present,
        "- **Fehlend bei uns: %d**" % len(missing),
        "",
        "## Fehlende Spiele (Trend zuerst)",
        "",
        "| # | Spiel | Konkurrenz-Slug | Gefunden bei |",
        "|---|---|---|---|",
    ]
    for i, g in enumerate(missing, 1):
        lines.append("| %d | %s | %s | %s |" % (i, g["name"], g["slug"], ", ".join(sorted(set(g["sources"])))))
    if a.note:
        lines += ["", "Hinweis: " + a.note]
    lines += ["", "Nur Kandidaten – vor dem Anlegen prüfen, ob es echte, aktive Codes gibt (keine erfundenen Codes).", ""]
    with open(os.path.join(a.out_dir, "competitor-gap-latest.md"), "w") as f:
        f.write("\n".join(lines))
    print("competitor games %d, present %d, missing %d, credits %d" % (len(competitor_games), present, len(missing), credits))
    return 0


if __name__ == "__main__":
    sys.exit(main())
