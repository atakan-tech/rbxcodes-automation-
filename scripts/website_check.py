"""Website-Check für https://rbxcodes.online

A) HTTP 200 und keine Cloudflare-Challenge: Startseiten, /codes, Sitemap,
   robots.txt und 3 Spielseiten aus der Sitemap.
B) Sprachwechsel auf Handy und PC: Knopf klicken, Pfad und <html lang> prüfen,
   neu laden, Sprache muss bleiben.
Fehler landen in einem GitHub-Issue, das sich bei Erfolg wieder schließt.
"""

import html
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import requests
from playwright.sync_api import sync_playwright

BASE = "https://rbxcodes.online"
ISSUE_TITLE = "Website-Check: Fehler"
BOT = "github-actions[bot]"
BUDGET = 180          # Sekunden für alle Tests
TIMEOUT = 15          # Sekunden pro Aktion
MARKERS = ("Just a moment", "cf-chl", "challenge-platform")
HTTP_PATHS = ["/", "/de/", "/es/", "/pt/", "/ja/", "/sitemap.xml", "/robots.txt"]
STARTS = {"/": "en-US", "/de/": "de-DE", "/es/": "es-ES", "/pt/": "pt-BR",
          "/fr/": "fr-FR", "/tr/": "tr-TR", "/ja/": "ja-JP"}
TARGETS = ["EN", "DE", "ES", "PT", "FR", "TR"]
DEVICES = {
    "Handy": {
        "viewport": {"width": 390, "height": 844},
        "is_mobile": True,
        "has_touch": True,
        "device_scale_factor": 3,
        "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) "
                      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.6 "
                      "Mobile/15E148 Safari/604.1 rbxcodeshealthcheck",
    },
    "PC": {
        "viewport": {"width": 1366, "height": 768},
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 rbxcodeshealthcheck",
    },
}
NO_WEBDRIVER = """
Object.defineProperty(Object.getPrototypeOf(navigator), 'webdriver',
                      {get: () => false, configurable: true});
"""

errors = []
deadline = 0.0


def lang_path(code):
    return "/" if code == "EN" else f"/{code.lower()}/"


def timeout_ms():
    left = deadline - time.monotonic()
    if left <= 1:
        raise TimeoutError("Zeitbudget aufgebraucht")
    return min(TIMEOUT, left) * 1000


def attempt(url, device, test):
    """Führt einen Test aus und wiederholt ihn bei Fehlschlag genau einmal."""
    message = ""
    for _ in range(2):
        try:
            return test()
        except Exception as exc:
            message = str(exc).strip().split("\n")[0][:300]
    errors.append(f"- **{url}** ({device}): {message}")
    print(f"FEHLER {url} ({device}): {message}", flush=True)
    return None


def check_response(response):
    if response is None:
        raise AssertionError("erwartet HTTP 200, tatsächlich keine Antwort")
    if response.status != 200:
        raise AssertionError(f"erwartet HTTP 200, tatsächlich HTTP {response.status}")
    body = response.text()
    # Cloudflare bettet diese Skripte (jsd, precursor/main.js) auch in normale Seiten ein (keine Challenge)
    cleaned = re.sub(r"challenge-platform(?:/h/[a-z])?/scripts/(?:jsd|precursor/main\.js)", "", body)
    found = [m for m in MARKERS if m in cleaned]
    if found:
        raise AssertionError(f"erwartet normale Seite, tatsächlich Cloudflare-Challenge {found}")
    return body


HEALTH_TOKEN = os.environ.get("HEALTH_TOKEN", "")


def block_assets(route):
    if route.request.resource_type in ("image", "font", "media"):
        route.abort()
    elif HEALTH_TOKEN and urlparse(route.request.url).hostname == "rbxcodes.online":
        # Geheimer Header nur an die eigene Seite, nie an fremde Server
        route.continue_(headers={**route.request.headers, "x-rbx-health": HEALTH_TOKEN})
    else:
        route.continue_()


def new_context(browser, device, locale):
    context = browser.new_context(
        **DEVICES[device],
        locale=locale,
        extra_http_headers={"Accept-Language": f"{locale},{locale[:2]};q=0.9"},
    )
    context.add_init_script(NO_WEBDRIVER)
    context.route("**/*", block_assets)
    return context


def check_http(browser, slot):
    # Echter Browser-Seitenaufruf statt context.request: Cloudflares Bot-Schutz
    # blockt Nicht-Browser-Anfragen mit Browser-User-Agent (403 "Just a moment").
    context = new_context(browser, "PC", "en-US")
    page = context.new_page()

    def fetch(url):
        def test():
            response = page.goto(url, timeout=timeout_ms())
            return check_response(response)
        return attempt(url, "PC", test)

    bodies = {path: fetch(BASE + path) for path in HTTP_PATHS}
    sitemap = bodies["/sitemap.xml"]
    if sitemap:
        locs = [html.unescape(u) for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", sitemap)]
        if "<sitemapindex" in sitemap:
            children, locs = locs[:5], []
            for child in children:
                body = fetch(child) or ""
                locs += [html.unescape(u) for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", body)]
        games = sorted(u for u in set(locs) if re.search(r"/codes/[^/]+", u))
        if len(games) < 3:
            errors.append(f"- **{BASE}/sitemap.xml** (PC): erwartet mindestens 3 "
                          f"Spielseiten, tatsächlich {len(games)}")
        for i in range(min(3, len(games))):
            fetch(games[(slot * 3 + i) % len(games)])
    context.close()


def check_language(browser, start, target, device):
    url = urljoin(BASE, start)

    def verify(page, step):
        path = urlparse(page.url).path
        lang = page.locator("html").get_attribute("lang", timeout=timeout_ms()) or ""
        if path != lang_path(target) or not lang.lower().startswith(target.lower()):
            raise AssertionError(
                f"{step}: erwartet Pfad {lang_path(target)} und lang={target.lower()}, "
                f"tatsächlich Pfad {path} und lang={lang or '(leer)'}")

    def test():
        context = new_context(browser, device, STARTS[start])
        try:
            page = context.new_page()
            check_response(page.goto(url, timeout=timeout_ms()))
            pill = page.locator(
                "a.rd-lang-pill", has_text=re.compile(rf"\b{target}\b", re.I)
            ).filter(visible=True).first
            pill.click(timeout=timeout_ms())
            page.wait_for_timeout(3000)
            page.wait_for_load_state(timeout=timeout_ms())
            verify(page, "nach Klick")
            check_response(page.reload(timeout=timeout_ms()))
            page.wait_for_timeout(1000)
            verify(page, "nach Neuladen")
        finally:
            context.close()

    attempt(f"{url} → {target}", device, test)


def language_cases(slot):
    fixed = [(s, t, d) for s, t in (("/de/", "EN"), ("/", "DE")) for d in DEVICES]
    pool = [(s, t, d) for s in STARTS for t in TARGETS for d in DEVICES
            if lang_path(t) != s and (s, t, d) not in fixed]
    return fixed + [pool[(slot * 4 + i) % len(pool)] for i in range(4)]


def run_checks():
    global deadline
    deadline = time.monotonic() + BUDGET
    slot = int(time.time() // 60) // 5
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # Sprachtests zuerst, damit sie bei langsamer Seite nicht leer ausgehen
        for case in language_cases(slot):
            print("Sprachtest:", *case, flush=True)
            check_language(browser, *case)
        check_http(browser, slot)
        browser.close()


def report():
    api = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}"
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
        "Accept": "application/vnd.github+json",
    })

    def call(method, path, **kwargs):
        response = session.request(method, api + path, timeout=20, **kwargs)
        response.raise_for_status()
        return response.json()

    # Nur Issues vom Bot: Fremde können im öffentlichen Repo nichts vortäuschen
    issues = call("GET", "/issues", params={"state": "open", "creator": BOT, "per_page": 100})
    issue = next((i for i in issues
                  if i["title"] == ISSUE_TITLE and "pull_request" not in i), None)
    now = datetime.now(timezone.utc)
    details = f"Stand: {now:%d.%m.%Y %H:%M} UTC\n\n" + "\n".join(errors)

    if errors:
        if issue is None:
            call("POST", "/issues", json={"title": ISSUE_TITLE, "body": details})
            return
        hour_ago = now - timedelta(hours=1)
        comments = call("GET", f"/issues/{issue['number']}/comments",
                        params={"since": f"{hour_ago:%Y-%m-%dT%H:%M:%SZ}", "per_page": 100})
        recent = any(
            c["user"]["login"] == BOT
            and datetime.fromisoformat(c["created_at"]) > hour_ago
            for c in comments)
        if not recent:
            call("POST", f"/issues/{issue['number']}/comments", json={"body": details})
    elif issue:
        call("POST", f"/issues/{issue['number']}/comments", json={"body": "Wieder OK ✅"})
        call("PATCH", f"/issues/{issue['number']}",
             json={"state": "closed", "state_reason": "completed"})


if __name__ == "__main__":
    try:
        run_checks()
    except Exception as exc:
        errors.append(f"- Skript abgebrochen: {type(exc).__name__}: {str(exc)[:300]}")
    report()
    print(f"{len(errors)} Fehler" if errors else "Alles OK")
    sys.exit(1 if errors else 0)
