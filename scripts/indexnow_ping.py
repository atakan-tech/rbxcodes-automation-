#!/usr/bin/env python3
"""IndexNow auto-ping for rbxcodes.online (Bing, Yandex, Seznam, Naver ...).

Reads the live sitemap index (https://rbxcodes.online/sitemap.xml), follows its
child sitemaps, and submits up to 100 URLs to https://api.indexnow.org/indexnow.
English URLs come first (homepages + EN game pages), then the localized pages.

Usage:
  python3 scripts/indexnow_ping.py            # submit up to 100 URLs
  python3 scripts/indexnow_ping.py --limit 50
  python3 scripts/indexnow_ping.py --dry-run  # only print what would be sent
  python3 scripts/indexnow_ping.py URL [URL]  # submit specific changed URLs

Exit code 0 when IndexNow answers HTTP 200 or 202, otherwise 1.
Stdlib only, no secrets needed (the IndexNow key is public by design).
"""
import argparse
import json
import re
import sys
import urllib.error
import urllib.request

HOST = "rbxcodes.online"
KEY = "1247bdbfe281b2ac2064f2941831c505"  # served at https://rbxcodes.online/<KEY>.txt
KEY_LOCATION = f"https://{HOST}/{KEY}.txt"
SITEMAP_INDEX = f"https://{HOST}/sitemap.xml"
ENDPOINT = "https://api.indexnow.org/indexnow"
UA = "rbxcodes-indexnow-ci/1.0 (+https://rbxcodes.online)"
LANG_PREFIX = re.compile(r"^https://rbxcodes\.online/(de|es|pt|fr|tr)(/|$)")


def get(url):
    req = urllib.request.Request(url, headers={"user-agent": UA})
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.status, res.read().decode("utf-8", "replace")


def locs(xml):
    return [m.strip() for m in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)]


def collect():
    status, xml = get(SITEMAP_INDEX)
    if status != 200:
        raise SystemExit(f"sitemap.xml HTTP {status}")
    entries = locs(xml)
    urls = []
    if "<sitemapindex" in xml:
        for child in entries:
            try:
                st, cx = get(child)
                if st == 200:
                    urls.extend(locs(cx))
                else:
                    print(f"warn: {child} HTTP {st}", file=sys.stderr)
            except urllib.error.URLError as e:
                print(f"warn: {child} {e}", file=sys.stderr)
    else:
        urls = entries
    urls = [u for u in dict.fromkeys(urls) if u.startswith(f"https://{HOST}/")]
    english = [u for u in urls if not LANG_PREFIX.match(u)]
    localized = [u for u in urls if LANG_PREFIX.match(u)]
    home = [f"https://{HOST}/"]
    return list(dict.fromkeys(home + english + localized))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*", help="specific URLs to submit (default: from sitemap)")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    limit = max(1, min(a.limit, 10000))
    urls = [u for u in dict.fromkeys(a.urls) if u.startswith(f"https://{HOST}/")] if a.urls else collect()
    urls = urls[:limit]
    if len(urls) < 1:
        raise SystemExit("no URLs to submit")

    # Key file must be reachable, otherwise IndexNow rejects with 403.
    st, body = get(KEY_LOCATION)
    if st != 200 or body.strip() != KEY:
        raise SystemExit(f"key file check failed: HTTP {st}")

    payload = {"host": HOST, "key": KEY, "keyLocation": KEY_LOCATION, "urlList": urls}
    if a.dry_run:
        print(json.dumps(payload, indent=1))
        return 0
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json; charset=utf-8", "user-agent": UA},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            code, text = res.status, res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode("utf-8", "replace")
    print(f"IndexNow HTTP {code} for {len(urls)} URLs (first: {urls[0]}) {text[:200]}".rstrip())
    return 0 if code in (200, 202) else 1


if __name__ == "__main__":
    sys.exit(main())
