"""HTTP helper with timeouts and rate-limit backoff. Stdlib only."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

USER_AGENT = "rbxcodes-automation/1.0 (+https://rbxcodes.online)"


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = ""):
        self.status = status
        self.url = url
        self.body = body
        super().__init__(f"HTTP {status} for {url}")


def chunked(items, size: int):
    if size <= 0:
        raise ValueError("batch size must be positive")
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def _header(headers, name: str):
    if not headers:
        return None
    getter = getattr(headers, "get", None)
    if getter is None:
        return None
    return getter(name) or getter(name.lower())


def _retry_after_seconds(headers):
    value = _header(headers, "Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds < 0:
        return 0.0
    return min(seconds, 30.0)


def fetch_bytes(url, *, opener=None, sleep=None, max_retries=4, timeout=20):
    """GET a URL and return the raw body.

    Retries timeouts, connection errors, HTTP 429, and HTTP 5xx.
    Other HTTP errors raise immediately so one missing resource
    does not stall the whole run.
    """
    opener = opener or urllib.request.urlopen
    sleep = sleep or time.sleep
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/xml, text/xml, */*",
        },
    )
    delay = 1.0
    last_status = 0
    last_body = ""
    for attempt in range(max_retries):
        try:
            with opener(request, timeout=timeout) as response:
                status = getattr(response, "status", 200) or 200
                body = response.read()
                if status == 429 or status >= 500:
                    last_status = status
                    last_body = body.decode("utf-8", "replace")[:500]
                    if attempt == max_retries - 1:
                        break
                    retry_after = _retry_after_seconds(getattr(response, "headers", {}))
                    sleep(delay if retry_after is None else retry_after)
                    delay = min(delay * 2, 30)
                    continue
                if status >= 400:
                    raise HttpError(status, url, body.decode("utf-8", "replace")[:500])
                return body
        except HttpError:
            raise
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read() or b""
            except Exception:
                raw = b""
            body_text = raw.decode("utf-8", "replace")[:500]
            if exc.code == 429 or exc.code >= 500:
                last_status = exc.code
                last_body = body_text
                if attempt == max_retries - 1:
                    break
                retry_after = _retry_after_seconds(getattr(exc, "headers", {}))
                sleep(delay if retry_after is None else retry_after)
                delay = min(delay * 2, 30)
                continue
            raise HttpError(exc.code, url, body_text) from exc
        except (TimeoutError, urllib.error.URLError, ConnectionError, OSError) as exc:
            last_status = 0
            last_body = str(exc)
            if attempt == max_retries - 1:
                break
            sleep(delay)
            delay = min(delay * 2, 30)
    raise HttpError(last_status or 0, url, last_body or "request failed")


def fetch_json(url, **kwargs):
    body = fetch_bytes(url, **kwargs)
    return json.loads(body.decode("utf-8"))


class Client:
    """Small client the collectors share. `pause_between` spaces calls out."""

    def __init__(self, pause=0.35, sleep=None, opener=None, timeout=20, max_retries=5):
        self.pause = pause
        self.sleep = sleep or time.sleep
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout
        self.max_retries = max_retries

    def get_bytes(self, url) -> bytes:
        return fetch_bytes(
            url,
            opener=self.opener,
            sleep=self.sleep,
            max_retries=self.max_retries,
            timeout=self.timeout,
        )

    def get_json(self, url):
        body = self.get_bytes(url)
        try:
            return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise HttpError(200, url, "response was not valid JSON") from exc

    def get_text(self, url) -> str:
        return self.get_bytes(url).decode("utf-8", "replace")

    def pause_between(self):
        if self.pause:
            self.sleep(self.pause)
