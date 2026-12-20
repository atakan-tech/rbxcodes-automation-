#!/usr/bin/env python3
"""Validate https://rbxcodes.online/feed.xml (RSS 2.0) and format the latest
code posts for X, Reddit and Buffer (free plan: RSS -> Buffer is not built in,
so the formatted texts can be pasted or queued manually / via Buffer drafts).

Usage:
  python3 scripts/social_rss_check.py            # check + print latest 5
  python3 scripts/social_rss_check.py --limit 10
  python3 scripts/social_rss_check.py --out reports/social-queue-latest.md

Exit code 0 if the feed is HTTP 200 and valid RSS 2.0 with complete items,
1 otherwise. If strict XML parsing fails, items are still extracted leniently
so the queue is produced, but the exit code stays 1. Stdlib only.
"""
import argparse
import datetime as dt
import html
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

FEED = "https://rbxcodes.online/feed.xml"
UA = "rbxcodes-social-rss-check/1.0 (+https://rbxcodes.online)"
TAGS = "#Roblox #RobloxCodes"


def fetch(url):
    req = urllib.request.Request(url, headers={"user-agent": UA})
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.status, res.headers.get("content-type", ""), res.read()


def lenient_items(text):
    items = []
    for block in re.findall(r"<item>(.*?)</item>", text, flags=re.S):
        def tag(name):
            m = re.search(r"<%s(?:\s[^>]*)?>(.*?)</%s>" % (name, name), block, flags=re.S)
            return html.unescape(m.group(1).strip()) if m else ""
        items.append({"title": tag("title"), "link": tag("link"), "pubDate": tag("pubDate"),
                      "guid": tag("guid"), "description": tag("description")})
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    problems = []
    try:
        status, ctype, raw = fetch(FEED)
    except Exception as e:
        print("FEHLER: feed.xml nicht erreichbar:", e)
        return 1
    text = raw.decode("utf-8", "replace")
    if status != 200:
        problems.append("HTTP %s" % status)
    if "xml" not in ctype:
        problems.append("Content-Type %s" % ctype)

    items = []
    try:
        root = ET.fromstring(raw)
        if root.tag != "rss" or root.get("version") != "2.0":
            problems.append("kein RSS 2.0 (root=%s version=%s)" % (root.tag, root.get("version")))
        ch = root.find("channel")
        if ch is None:
            problems.append("channel fehlt")
        else:
            for it in ch.findall("item"):
                items.append({k: (it.findtext(k) or "").strip() for k in ("title", "link", "pubDate", "guid", "description")})
    except ET.ParseError as e:
        problems.append("XML nicht wohlgeformt: %s" % e)
        items = lenient_items(text)

    if not items:
        problems.append("keine <item>-Eintraege")
    incomplete = [i for i in items if not (i["title"] and i["link"] and i["pubDate"] and i["guid"])]
    if incomplete:
        problems.append("%d Items ohne title/link/pubDate/guid" % len(incomplete))

    # newest first, de-duplicate by link (feed lists one item per new code)
    def ts(i):
        try:
            return dt.datetime.strptime(i["pubDate"], "%a, %d %b %Y %H:%M:%S %Z")
        except Exception:
            return dt.datetime.min
    seen, latest = set(), []
    for i in sorted(items, key=ts, reverse=True):
        if i["link"] in seen:
            continue
        seen.add(i["link"])
        latest.append(i)
    latest = latest[: max(1, a.limit)]

    out = []
    out.append("# Social Queue aus /feed.xml")
    out.append("")
    out.append("Feed: %s · HTTP %s · %s · Items: %d · verschiedene Spiele: %d" % (
        FEED, status, ctype, len(items), len(seen)))
    out.append("Status: " + ("OK – valides RSS 2.0" if not problems else "PROBLEM – " + "; ".join(problems)))
    out.append("")
    for n, i in enumerate(latest, 1):
        game = re.sub(r"\s*Codes\b.*$", "", i["title"]).strip() or i["title"]
        code = i["description"]
        x = "%s: neuer Code%s! Alle aktiven Codes: %s %s" % (game, (" " + code) if code else "", i["link"], TAGS)
        if len(x) > 280:
            x = "%s: neue Codes! %s %s" % (game, i["link"], TAGS)
        rd_title = "%s Codes (updated %s)" % (game, i["pubDate"][5:16].strip())
        buf = "%s – neue Codes verfuegbar: %s %s" % (game, i["link"], TAGS)
        out += ["## %d. %s" % (n, i["title"]), "",
                "- Link: %s" % i["link"], "- Datum: %s" % i["pubDate"], "",
                "**X (max. 280):**", "", "> " + x, "",
                "**Reddit (Titel + Link-Post):**", "", "> %s" % rd_title, "> %s" % i["link"], "",
                "**Buffer:**", "", "> " + buf, ""]
    result = "\n".join(out)
    print(result)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w") as f:
            f.write(result + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(result + "\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
