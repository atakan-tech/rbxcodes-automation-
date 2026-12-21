#!/usr/bin/env python3
"""Audit rbxcodes.online for broken links and missing SEO metadata."""

import os
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, urldefrag
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = os.getenv("SITE_URL", "https://rbxcodes.online").rstrip("/")
REPORT_FILE = ROOT / "data/seo-audit.md"

LANGUAGES = ("en", "de", "es", "pt", "fr", "tr")
USER_AGENT = "RBXCodesHealthCheck/1.0 (SEO-Audit)"
TIMEOUT = 15
MAX_PAGES = int(os.getenv("SEO_MAX_PAGES", "250"))
MAX_INTERNAL_LINKS = int(os.getenv("SEO_MAX_INTERNAL_LINKS", "150"))
REQUEST_DELAY = float(os.getenv("SEO_REQUEST_DELAY", "0.25"))
SKIP_LINK_SEGMENTS = (
    "/api/",
    "/auth/",
    "/login",
    "/account",
    "/favorites",
    "/settings",
    "/offline",
    "/theme",
    "/consent",
    "/newsletter",
    "/partners/apply",
)


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.in_title = False
        self.description = False
        self.viewport = False
        self.canonical = False
        self.hreflang = set()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag.lower() == "title":
            self.in_title = True

        if tag.lower() == "meta":
            name = (attrs.get("name") or "").lower()
            if name == "description" and attrs.get("content", "").strip():
                self.description = True
            if name == "viewport" and attrs.get("content", "").strip():
                self.viewport = True

        if tag.lower() == "link":
            rel = (attrs.get("rel") or "").lower().split()

            if "canonical" in rel and attrs.get("href"):
                self.canonical = True

            if "alternate" in rel and attrs.get("hreflang"):
                self.hreflang.add(attrs["hreflang"].lower())

        if tag.lower() == "a" and attrs.get("href"):
            self.links.add(attrs["href"].strip())

    def handle_endtag(self, tag):
        if tag.lower() == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def fetch(url):
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xml;q=0.9,*/*;q=0.8",
        },
    )

    with urlopen(request, timeout=TIMEOUT) as response:
        content_type = response.headers.get("Content-Type", "")
        body = response.read(3_000_000)
        charset = response.headers.get_content_charset() or "utf-8"

        return (
            response.status,
            body.decode(charset, errors="replace"),
            content_type,
        )


def find_sitemaps():
    return [
        path for path in ROOT.rglob("sitemap*.xml")
        if ".git" not in path.parts
        and "node_modules" not in path.parts
    ]


def get_sitemap_urls():
    urls = set()
    visited = set()

    def read_sitemap(url):
        if url in visited:
            return

        visited.add(url)

        try:
            status, body, _ = fetch(url)
            if status != 200:
                print(f"Sitemap-Fehler: {url} ({status})")
                return

            root = ET.fromstring(body)
        except Exception as exc:
            print(f"Sitemap konnte nicht gelesen werden: {url}: {exc}")
            return

        for element in root.iter():
            tag = element.tag.split("}")[-1]

            if tag != "loc" or not element.text:
                continue

            value = element.text.strip()

            if not value.startswith(("http://", "https://")):
                continue

            if urlparse(value).netloc != urlparse(DOMAIN).netloc:
                continue

            # Sitemap-Index: weitere Sitemaps laden.
            if "sitemap" in urlparse(value).path.lower():
                read_sitemap(value)
            else:
                urls.add(value)

    local_sitemaps = find_sitemaps()

    if local_sitemaps:
        for path in local_sitemaps:
            try:
                root = ET.parse(path).getroot()
                for element in root.iter():
                    if element.tag.split("}")[-1] == "loc" and element.text:
                        value = element.text.strip()
                        if value.startswith(("http://", "https://")):
                            if urlparse(value).netloc == urlparse(DOMAIN).netloc:
                                if "sitemap" in urlparse(value).path.lower():
                                    read_sitemap(value)
                                else:
                                    urls.add(value)
            except (ET.ParseError, OSError) as exc:
                print(f"Lokale Sitemap fehlerhaft: {path}: {exc}")
    else:
        read_sitemap(f"{DOMAIN}/sitemap.xml")

    return sorted(urls)


def is_internal(url):
    return urlparse(url).netloc == urlparse(DOMAIN).netloc


def normalize_url(base, href):
    absolute = urljoin(base, href)
    absolute, _ = urldefrag(absolute)
    parsed = urlparse(absolute)

    if parsed.scheme not in ("http", "https"):
        return None

    return absolute


def check_page(url):
    result = {
        "url": url,
        "status": None,
        "title": False,
        "description": False,
        "viewport": False,
        "canonical": False,
        "hreflang_missing": [],
        "links": [],
        "error": None,
    }

    try:
        status, body, content_type = fetch(url)
        result["status"] = status

        if status != 200:
            result["error"] = f"HTTP {status}"
            return result

        if "html" not in content_type.lower() and "<html" not in body[:2000].lower():
            result["error"] = "Kein HTML-Dokument"
            return result

        parser = PageParser()
        parser.feed(body)

        result["title"] = bool(parser.title.strip())
        result["description"] = parser.description
        result["viewport"] = parser.viewport
        result["canonical"] = parser.canonical

        result["hreflang_missing"] = [
            lang for lang in LANGUAGES
            if lang not in parser.hreflang
        ]

        for href in parser.links:
            target = normalize_url(url, href)
            if target and is_internal(target):
                result["links"].append(target)

    except HTTPError as exc:
        result["status"] = exc.code
        result["error"] = f"HTTP {exc.code}"
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        result["error"] = str(exc)

    return result


def should_skip_internal_link(url):
    path = urlparse(url).path.lower()
    if path == "/lang" or path.endswith("/lang"):
        return True
    return any(seg in path for seg in SKIP_LINK_SEGMENTS)


def check_link_status(url):
    for method in ("HEAD", "GET"):
        request = Request(
            url,
            method=method,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        try:
            with urlopen(request, timeout=TIMEOUT) as response:
                return response.status
        except HTTPError as exc:
            if method == "HEAD" and exc.code in (405, 501):
                continue
            return exc.code
    return 0


def check_internal_links(urls, already_checked=None):
    checked = dict(already_checked or {})
    broken = []

    candidates = [
        url for url in sorted(urls)
        if url not in checked and not should_skip_internal_link(url)
    ][:MAX_INTERNAL_LINKS]

    for url in candidates:
        try:
            status = check_link_status(url)
            checked[url] = status

            if status >= 400:
                broken.append((url, status))
        except Exception as exc:
            checked[url] = str(exc)
            broken.append((url, str(exc)))

        time.sleep(REQUEST_DELAY)

    return broken


def markdown_list(items, empty_message="Keine gefunden."):
    if not items:
        return f"- {empty_message}"

    return "\n".join(f"- {item}" for item in items)


def main():
    print("Lade Sitemap-URLs ...")
    urls = get_sitemap_urls()

    if not urls:
        raise RuntimeError(
            "Keine Seiten gefunden. Prüfe deine Sitemap-Dateien."
        )

    urls = urls[:MAX_PAGES]
    print(f"{len(urls)} Seiten werden geprüft.")

    results = []

    for index, url in enumerate(urls, start=1):
        print(f"[{index}/{len(urls)}] {url}")
        results.append(check_page(url))
        time.sleep(REQUEST_DELAY)

    broken_pages = [
        item for item in results
        if item["status"] != 200
    ]

    missing_title = [item["url"] for item in results if not item["title"]]
    missing_description = [
        item["url"] for item in results if not item["description"]
    ]
    missing_viewport = [
        item["url"] for item in results if not item["viewport"]
    ]
    missing_canonical = [
        item["url"] for item in results if not item["canonical"]
    ]

    missing_hreflang = [
        item for item in results if item["hreflang_missing"]
    ]

    internal_links = set()
    for item in results:
        internal_links.update(item["links"])

    already_checked = {item["url"]: item["status"] for item in results if item["status"] is not None}
    print(f"Prüfe bis zu {MAX_INTERNAL_LINKS} von {len(internal_links)} internen Links ...")
    broken_links = check_internal_links(internal_links, already_checked=already_checked)

    status_counts = Counter(
        str(item["status"] or item["error"] or "Unbekannt")
        for item in results
    )

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# SEO-Audit",
        "",
        f"Letzte Prüfung: {now}",
        "",
        "## Zusammenfassung",
        "",
        f"- Geprüfte Seiten: **{len(results)}**",
        f"- Fehlerhafte Seiten: **{len(broken_pages)}**",
        f"- Defekte interne Links: **{len(broken_links)}**",
        f"- Fehlende Title-Tags: **{len(missing_title)}**",
        f"- Fehlende Meta-Descriptions: **{len(missing_description)}**",
        f"- Fehlende Viewport-Tags: **{len(missing_viewport)}**",
        f"- Fehlende Canonical-Tags: **{len(missing_canonical)}**",
        f"- Seiten mit fehlenden hreflang-Angaben: **{len(missing_hreflang)}**",
        "",
        "## HTTP-Statusverteilung",
        "",
    ]

    for status, count in sorted(status_counts.items()):
        lines.append(f"- {status}: {count}")

    lines.extend(["", "## Fehlerhafte Seiten", ""])

    lines.extend(
        markdown_list([
            f"{item['url']} - {item['error'] or item['status']}"
            for item in broken_pages
        ]).splitlines()
    )

    lines.extend(["", "## Defekte interne Links", ""])
    lines.extend(
        markdown_list([
            f"{url} - HTTP {status}"
            for url, status in broken_links
        ]).splitlines()
    )

    sections = [
        ("Fehlende Title-Tags", missing_title),
        ("Fehlende Meta-Descriptions", missing_description),
        ("Fehlende Viewport-Tags", missing_viewport),
        ("Fehlende Canonical-Tags", missing_canonical),
    ]

    for heading, items in sections:
        lines.extend(["", f"## {heading}", ""])
        lines.extend(markdown_list(items).splitlines())

    lines.extend(["", "## Fehlende hreflang-Angaben", ""])

    if missing_hreflang:
        for item in missing_hreflang:
            missing = ", ".join(item["hreflang_missing"])
            lines.append(f"- {item['url']} - fehlt: {missing}")
    else:
        lines.append("- Keine gefunden.")

    lines.extend([
        "",
        "## Hinweise",
        "",
        "- Der Audit prüft die in den Sitemaps enthaltenen Seiten.",
        "- Interne Links werden auf HTTP-Fehler geprüft.",
        "- hreflang wird auf die sechs konfigurierten Sprachen geprüft.",
        "- Externe Links werden nicht auf Erreichbarkeit geprüft.",
        "",
    ])

    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text("\n".join(lines), encoding="utf-8")

    print(f"SEO-Report gespeichert: {REPORT_FILE}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"SEO-Audit fehlgeschlagen: {exc}", file=sys.stderr)
        sys.exit(1)