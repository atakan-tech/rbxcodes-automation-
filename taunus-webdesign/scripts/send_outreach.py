#!/usr/bin/env python3
"""Send Taunus Webdesign outreach emails with daily and timing limits."""

from __future__ import annotations

import argparse
import json
import os
import re
import smtplib
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "data" / "queue.json"
STATE_PATH = ROOT / "state" / "sent.json"
TEMPLATE_PATH = ROOT / "templates" / "outreach.txt"

BERLIN = ZoneInfo("Europe/Berlin")
WINDOW_START = (5, 55)
WINDOW_END = (11, 0)
MAX_PER_DAY = 10
MIN_GAP = timedelta(minutes=25)
HTTPS_RE = re.compile(r"https://")
PLACEHOLDER_RE = re.compile(r"\{[a-z_]+\}")
EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002702-\U000027B0"
    "\U000024C2-\U000025B6"
    "\U00002600-\U000026FF"
    "]+"
)
FORBIDDEN_PHRASE = "kleines Webdesign-Team"
USER_AGENT = "taunus-webdesign-outreach/1.0"


def now_berlin() -> datetime:
    return datetime.now(BERLIN)


def load_json(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    tmp.replace(path)


def load_template() -> str:
    return TEMPLATE_PATH.read_text(encoding="utf-8")


def greeting_for(entry: dict) -> str:
    surname = (entry.get("owner_surname") or "").strip()
    if surname:
        return f"Sehr geehrter Herr {surname},"
    return "Sehr geehrte Damen und Herren,"


TRADE_LABELS = {
    "Kfz-B": "Kfz-Betrieb",
    "Elektro": "Elektrotechnik",
    "Maler": "Malerarbeiten",
    "Heizungs- und Sanitär": "Heizung und Sanitär",
    "Dachdecker": "Dachdeckerarbeiten",
    "Schreinerei": "Schreinerarbeiten",
}


def trade_label(entry: dict) -> str:
    raw = (entry.get("trade_prefix") or "").strip()
    return TRADE_LABELS.get(raw, raw)


def paragraph1_for(entry: dict) -> str:
    problem = (entry.get("website_problem") or "").strip()
    company = (entry.get("company") or "").strip()
    city = (entry.get("city") or "").strip()
    trade = trade_label(entry)
    rating = (entry.get("google_rating") or "").strip()
    parts = []
    if problem:
        parts.append(problem)
    if trade and city:
        parts.append(f"Wir kennen die Anforderungen im Bereich {trade} in {city}.")
    elif company and city:
        parts.append(f"Dabei geht es um {company} in {city}.")
    if rating:
        parts.append(f"Auf Google liegt die Bewertung derzeit bei {rating} Sternen.")
    return " ".join(parts)


def render_email(entry: dict, template: str | None = None) -> tuple[str, str]:
    raw = template if template is not None else load_template()
    filled = raw.format(
        company=(entry.get("company") or "").strip(),
        greeting=greeting_for(entry),
        paragraph1=paragraph1_for(entry),
        preview_url=(entry.get("preview_url") or "").strip(),
    )
    lines = filled.splitlines()
    if not lines or not lines[0].startswith("Subject:"):
        raise ValueError("outreach template must start with a Subject line")
    subject = lines[0].split(":", 1)[1].strip()
    body = "\n".join(lines[1:]).lstrip("\n")
    if not body.endswith("\n"):
        body += "\n"
    return subject, body


def validate_rendered(subject: str, body: str, preview_url: str) -> None:
    text = f"{subject}\n{body}"
    leftover = PLACEHOLDER_RE.findall(text)
    if leftover:
        raise ValueError(f"unfilled template placeholders: {', '.join(leftover)}")
    if "!" in text:
        raise ValueError("outreach text must not contain '!'")
    if EMOJI_RE.search(text):
        raise ValueError("outreach text must not contain emojis")
    if FORBIDDEN_PHRASE in text:
        raise ValueError(f"outreach text must not contain {FORBIDDEN_PHRASE!r}")
    https_count = len(HTTPS_RE.findall(text))
    if https_count != 1:
        raise ValueError(f"outreach text must contain exactly 1 https:// link, found {https_count}")
    if preview_url not in text:
        raise ValueError("rendered email is missing the preview URL")
    if not preview_url.startswith("https://"):
        raise ValueError("preview_url must start with https://")


def preview_returns_200(url: str) -> bool:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return int(response.status) == 200
    except urllib.error.HTTPError as exc:
        return int(exc.code) == 200
    except (urllib.error.URLError, TimeoutError, ValueError):
        return False


def parse_sent_at(value: str | None) -> datetime | None:
    if not value:
        return None
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=BERLIN)
    return stamp.astimezone(BERLIN)


def in_send_window(moment: datetime) -> bool:
    local = moment.astimezone(BERLIN)
    start = local.replace(hour=WINDOW_START[0], minute=WINDOW_START[1], second=0, microsecond=0)
    end = local.replace(hour=WINDOW_END[0], minute=WINDOW_END[1], second=0, microsecond=0)
    return start <= local <= end


def sent_ids_for_day(state: dict, day: str) -> list[str]:
    days = state.get("days") or {}
    raw = days.get(day) or []
    ids = []
    for item in raw:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict) and item.get("id"):
            ids.append(str(item["id"]))
    return ids


def queued_entries(queue: list[dict], entry_id: str | None = None) -> list[dict]:
    selected = []
    for entry in queue:
        if entry_id and entry.get("id") != entry_id:
            continue
        if entry.get("status") == "queued":
            selected.append(entry)
    if entry_id and not selected:
        known = next((item for item in queue if item.get("id") == entry_id), None)
        if known is None:
            raise SystemExit(f"unknown queue id: {entry_id}")
        raise SystemExit(f"queue id {entry_id} is not queued (status={known.get('status')})")
    return selected


def skip_reason(state: dict, moment: datetime, force_time: bool) -> str | None:
    day = moment.astimezone(BERLIN).date().isoformat()
    already = sent_ids_for_day(state, day)
    if len(already) >= MAX_PER_DAY:
        return f"daily limit of {MAX_PER_DAY} emails already reached for {day}"
    if force_time:
        return None
    if not in_send_window(moment):
        local = moment.astimezone(BERLIN).strftime("%H:%M")
        return f"outside Europe/Berlin send window 05:55-11:00 (now {local})"
    last_sent = parse_sent_at(state.get("last_sent_at"))
    if last_sent is not None and moment.astimezone(BERLIN) - last_sent < MIN_GAP:
        wait = MIN_GAP - (moment.astimezone(BERLIN) - last_sent)
        minutes = max(1, int(wait.total_seconds() // 60) + (1 if wait.total_seconds() % 60 else 0))
        return f"last email was sent less than 25 minutes ago ({minutes} min remaining)"
    return None


def send_smtp(subject: str, body: str, to_addr: str) -> None:
    user = (os.environ.get("TAUNUS_GMAIL_USER") or "").strip()
    password = os.environ.get("TAUNUS_GMAIL_APP_PASSWORD") or ""
    if not user or not password:
        raise SystemExit("TAUNUS_GMAIL_USER and TAUNUS_GMAIL_APP_PASSWORD must be set")
    message = EmailMessage()
    message["From"] = user
    message["To"] = to_addr
    message["Subject"] = subject
    message["Reply-To"] = user
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(user, password)
        smtp.send_message(message)


def mark_sent(queue: list[dict], state: dict, entry: dict, moment: datetime) -> None:
    stamp = moment.astimezone(BERLIN).isoformat(timespec="seconds")
    day = moment.astimezone(BERLIN).date().isoformat()
    entry["status"] = "sent"
    entry["sent_at"] = stamp
    days = state.setdefault("days", {})
    day_items = list(days.get(day) or [])
    day_items.append(entry["id"])
    days[day] = day_items
    state["last_sent_at"] = stamp
    save_json(QUEUE_PATH, queue)
    save_json(STATE_PATH, state)


def process_entry(entry: dict, *, dry_run: bool, queue: list[dict], state: dict, moment: datetime) -> None:
    preview_url = (entry.get("preview_url") or "").strip()
    email = (entry.get("email") or "").strip()
    if not email or "@" not in email:
        raise ValueError(f"{entry.get('id')}: missing recipient email")
    if not preview_returns_200(preview_url):
        raise ValueError(f"{entry.get('id')}: preview_url did not return HTTP 200: {preview_url}")
    subject, body = render_email(entry)
    validate_rendered(subject, body, preview_url)
    print(f"=== {entry.get('id')} -> {email} ===")
    print(f"Subject: {subject}")
    print(body, end="" if body.endswith("\n") else "\n")
    if dry_run:
        print(f"[dry-run] not sending {entry.get('id')}")
        return
    send_smtp(subject, body, email)
    mark_sent(queue, state, entry, moment)
    print(f"[sent] {entry.get('id')} -> {email}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send Taunus Webdesign outreach emails")
    parser.add_argument("--dry-run", action="store_true", help="Render and validate without sending or writing state")
    parser.add_argument("--force-time", action="store_true", help="Ignore the Europe/Berlin window and 25-minute gap")
    parser.add_argument("--id", dest="entry_id", help="Only process this queue id")
    parser.add_argument("--all", action="store_true", help="Process every queued entry (dry-run) or remaining daily quota")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    queue = load_json(QUEUE_PATH)
    state = load_json(STATE_PATH)
    if not isinstance(queue, list):
        raise SystemExit("queue.json must contain a list")
    if not isinstance(state, dict):
        raise SystemExit("sent.json must contain an object")

    moment = now_berlin()
    reason = skip_reason(state, moment, args.force_time)
    if reason and not args.dry_run:
        print(reason)
        return 0
    if reason and args.dry_run and not args.force_time:
        print(f"[dry-run] {reason}")

    candidates = queued_entries(queue, args.entry_id)
    if not candidates:
        print("no queued outreach entries")
        return 0

    if args.dry_run and args.all:
        selected = candidates
    else:
        selected = candidates[:1]

    errors = 0
    processed = 0
    for entry in selected:
        if not args.dry_run:
            live_reason = skip_reason(state, now_berlin(), args.force_time)
            if live_reason:
                print(live_reason)
                break
            if processed >= 1:
                print("stopping after 1 email this run")
                break
        try:
            process_entry(entry, dry_run=args.dry_run, queue=queue, state=state, moment=now_berlin())
            processed += 1
        except Exception as exc:  # noqa: BLE001 - surface the first failure after logging
            errors += 1
            print(f"ERROR {entry.get('id')}: {exc}", file=sys.stderr)
            if not args.all:
                return 1
    if errors:
        return 1
    print(f"processed {processed} outreach entr{'y' if processed == 1 else 'ies'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
