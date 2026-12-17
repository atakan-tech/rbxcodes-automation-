#!/usr/bin/env python3
"""Read new messages from the Discord channel #codes-feed and write data/discord-feed.json.

The channel follows official Roblox game announcement channels. Messages are read
with the read-only bot "RBX Codes Feed Reader" through the Discord REST API v10.
The bot token comes from the environment variable DISCORD_BOT_TOKEN and is never
printed or written to a file.

Follow-confirmation system messages (type 12, posted when a channel is followed)
are not stored as items; they are kept in "followedChannels" instead.
Nothing is invented: candidate codes are only tokens that a message labels as a code.
This file is separate from data/codes.json and is not read by the other collectors.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.codes import extract_codes  # noqa: E402
from rbxlib.io import load_json, write_json_if_semantic_change  # noqa: E402
from rbxlib.runtime import repo_root_from, utc_now  # noqa: E402

API = "https://discord.com/api/v10"
DEFAULT_CHANNEL_ID = "1583222903275659356"
USER_AGENT = "DiscordBot (https://rbxcodes.online, 1.0) RBXCodesFeedReader"
OUTPUT = Path("data") / "discord-feed.json"
MAX_ITEMS = 100
MAX_DETECTED = 200
PAGE_SIZE = 100
MAX_PAGES = 20
CHANNEL_FOLLOW_ADD = 12


class DiscordError(Exception):
    pass


def api_get(path: str, token: str, *, opener=None, sleep=None):
    opener = opener or urllib.request.urlopen
    sleep = sleep or time.sleep
    request = urllib.request.Request(
        API + path,
        headers={"Authorization": "Bot " + token, "User-Agent": USER_AGENT},
    )
    last = ""
    for attempt in range(4):
        try:
            with opener(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                wait = 2.0 * (attempt + 1)
                try:
                    body = json.loads(exc.read().decode("utf-8"))
                    wait = min(float(body.get("retry_after", wait)), 30.0)
                except Exception:
                    pass
                last = f"HTTP {exc.code}"
                sleep(wait)
                continue
            hint = {
                401: "token rejected (check the DISCORD_BOT_TOKEN secret)",
                403: "bot lacks access to the channel (needs View Channel + Read Message History)",
                404: "channel not found",
            }.get(exc.code, "")
            raise DiscordError(f"Discord API HTTP {exc.code} {hint}".strip()) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = type(exc).__name__
            sleep(2.0 * (attempt + 1))
    raise DiscordError(f"Discord API request failed after retries ({last})")


def fetch_messages(channel_id: str, token: str, after: str | None, getter=api_get) -> list[dict]:
    """Return messages, oldest first. With a cursor, page forward until caught up."""
    collected: dict[str, dict] = {}
    cursor = after
    for _ in range(MAX_PAGES):
        query = {"limit": str(PAGE_SIZE)}
        if cursor:
            query["after"] = cursor
        batch = getter(
            f"/channels/{channel_id}/messages?" + urllib.parse.urlencode(query), token
        )
        if not isinstance(batch, list) or not batch:
            break
        for message in batch:
            collected[message["id"]] = message
        if not cursor or len(batch) < PAGE_SIZE:
            break
        newest = max(batch, key=lambda m: int(m["id"]))["id"]
        if int(newest) <= int(cursor):
            break
        cursor = newest
    return sorted(collected.values(), key=lambda m: int(m["id"]))


def clean_markdown(text: str) -> str:
    text = re.sub(r"<a?:(\w+):\d+>", "", text)
    text = re.sub(r"<@[!&]?\d+>|@everyone|@here", "", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    return text.strip()


def embed_texts(message: dict) -> list[dict]:
    out = []
    for embed in message.get("embeds") or []:
        fields = [
            {"name": (f.get("name") or "").strip(), "value": (f.get("value") or "").strip()}
            for f in embed.get("fields") or []
        ]
        entry = {
            "title": (embed.get("title") or "").strip(),
            "description": (embed.get("description") or "").strip(),
            "url": embed.get("url") or "",
            "author": ((embed.get("author") or {}).get("name") or "").strip(),
            "fields": fields,
        }
        if entry["title"] or entry["description"] or fields:
            out.append(entry)
    return out


def component_texts(message: dict) -> list[str]:
    """Text from Components V2 messages (type 10 text displays)."""
    texts: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("content"), str) and node.get("type") == 10:
                texts.append(node["content"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(message.get("components") or [])
    return texts


def message_text(message: dict) -> str:
    parts = [message.get("content") or ""]
    for embed in embed_texts(message):
        parts.append(embed["title"])
        parts.append(embed["description"])
        for field in embed["fields"]:
            parts.append(f"{field['name']}: {field['value']}" if field["name"] else field["value"])
    parts.extend(component_texts(message))
    snapshot = message.get("message_snapshots") or []
    for snap in snapshot:
        inner = snap.get("message") or {}
        parts.append(inner.get("content") or "")
        for embed in embed_texts(inner):
            parts.append(embed["title"])
            parts.append(embed["description"])
    return "\n".join(p for p in parts if p and p.strip())


def source_name(message: dict) -> str:
    author = message.get("author") or {}
    return (author.get("global_name") or author.get("username") or "").strip()


def to_utc(timestamp: str | None) -> str:
    if not timestamp:
        return ""
    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return timestamp


def follow_entry(message: dict) -> dict:
    ref = message.get("message_reference") or {}
    content = (message.get("content") or "").strip()
    guild, _, channel = content.partition(" #")
    return {
        "messageId": message["id"],
        "followedAt": to_utc(message.get("timestamp")),
        "label": content,
        "guildName": guild.strip(),
        "channelName": channel.strip(),
        "sourceGuildId": ref.get("guild_id") or "",
        "sourceChannelId": ref.get("channel_id") or "",
    }


def candidates(text: str) -> list[dict]:
    cleaned = "\n".join(clean_markdown(line) for line in text.splitlines())
    return extract_codes(cleaned)


def build_item(message: dict) -> dict | None:
    text = message_text(message)
    if not text.strip() and not (message.get("attachments") or []):
        return None
    ref = message.get("message_reference") or {}
    item = {
        "id": message["id"],
        "timestamp": to_utc(message.get("timestamp")),
        "editedAt": to_utc(message.get("edited_timestamp")) or None,
        "source": source_name(message),
        "webhookId": message.get("webhook_id") or None,
        "content": (message.get("content") or "").strip(),
        "embeds": embed_texts(message),
        "attachments": [a.get("url") for a in message.get("attachments") or [] if a.get("url")],
        "candidateCodes": candidates(text),
    }
    extra = component_texts(message)
    if extra:
        item["componentTexts"] = extra
    if ref.get("guild_id"):
        item["sourceGuildId"] = ref.get("guild_id")
    return item


def merge_document(previous: dict, messages: list[dict], channel_id: str, now: str) -> tuple[dict, int]:
    items = {item["id"]: item for item in previous.get("items") or [] if item.get("id")}
    follows = {
        entry["messageId"]: entry
        for entry in previous.get("followedChannels") or []
        if entry.get("messageId")
    }
    previous_detected = list(previous.get("detectedCodes") or [])
    last_id = previous.get("lastMessageId") or None
    new_items = 0

    for message in messages:
        mid = message["id"]
        if last_id is None or int(mid) > int(last_id):
            last_id = mid
        if message.get("type") == CHANNEL_FOLLOW_ADD:
            follows[mid] = follow_entry(message)
            continue
        item = build_item(message)
        if item is None:
            continue
        if mid not in items:
            new_items += 1
        items[mid] = item

    ordered_items = sorted(items.values(), key=lambda i: int(i["id"]))[-MAX_ITEMS:]
    ordered_follows = sorted(follows.values(), key=lambda f: int(f["messageId"]))
    # detectedCodes mirrors the stored items, so edited messages stay consistent.
    # Candidates from items that fell off the cap are kept from the previous file.
    kept_ids = {item["id"] for item in ordered_items}
    detected = [
        d for d in previous_detected if d.get("messageId") and d["messageId"] not in kept_ids
    ]
    for item in ordered_items:
        for cand in item.get("candidateCodes") or []:
            detected.append(
                {
                    "code": cand["code"],
                    "reward": cand.get("reward") or "",
                    "status": cand.get("status") or "active",
                    "source": item.get("source") or "",
                    "messageId": item["id"],
                    "timestamp": item.get("timestamp") or "",
                }
            )
    detected = sorted(detected, key=lambda d: int(d["messageId"]))[-MAX_DETECTED:]

    document = {
        "updatedAt": now,
        "channelId": channel_id,
        "lastMessageId": last_id,
        "followedChannels": ordered_follows,
        "items": ordered_items,
        "detectedCodes": detected,
    }
    return document, new_items


def derive_detected(document: dict, previous: dict) -> list[dict]:
    items = document.get("items") or []
    kept_ids = {item["id"] for item in items}
    detected = [
        d
        for d in previous.get("detectedCodes") or []
        if d.get("messageId") and d["messageId"] not in kept_ids
    ]
    for item in items:
        for cand in item.get("candidateCodes") or []:
            detected.append(
                {
                    "code": cand["code"],
                    "reward": cand.get("reward") or "",
                    "status": cand.get("status") or "active",
                    "source": item.get("source") or "",
                    "messageId": item["id"],
                    "timestamp": item.get("timestamp") or "",
                }
            )
    return sorted(detected, key=lambda d: int(d["messageId"]))[-MAX_DETECTED:]


def refresh_edited(document_items: list[dict], latest: list[dict]) -> None:
    """Update stored items whose Discord message was edited."""
    by_id = {m["id"]: m for m in latest}
    for index, item in enumerate(document_items):
        message = by_id.get(item["id"])
        if not message or message.get("type") == CHANNEL_FOLLOW_ADD:
            continue
        edited = to_utc(message.get("edited_timestamp")) or None
        if edited and edited != item.get("editedAt"):
            rebuilt = build_item(message)
            if rebuilt:
                document_items[index] = rebuilt


def run(root: Path) -> int:
    token = (os.environ.get("DISCORD_BOT_TOKEN") or "").strip()
    channel_id = (os.environ.get("DISCORD_CHANNEL_ID") or DEFAULT_CHANNEL_ID).strip()
    if not token:
        print("DISCORD_BOT_TOKEN is not set.")
        return 1

    path = root / OUTPUT
    previous = load_json(path, {})
    if not isinstance(previous, dict):
        previous = {}
    if previous.get("channelId") and previous.get("channelId") != channel_id:
        previous = {}
    after = previous.get("lastMessageId") or None

    try:
        messages = fetch_messages(channel_id, token, after)
        latest = messages if not after else api_get(
            f"/channels/{channel_id}/messages?limit=50", token
        )
    except DiscordError as exc:
        print(str(exc))
        return 1

    document, new_items = merge_document(previous, messages, channel_id, utc_now())
    if isinstance(latest, list) and after:
        refresh_edited(document["items"], latest)
        # Re-derive detectedCodes from the (possibly edited) stored items.
        document["detectedCodes"] = derive_detected(document, previous)

    changed = write_json_if_semantic_change(path, document, ignore=("updatedAt",))
    print(
        f"Fetched {len(messages)} message(s); {new_items} new announcement(s); "
        f"{len(document['items'])} stored item(s); {len(document['followedChannels'])} followed channel(s); "
        f"{len(document['detectedCodes'])} candidate code(s); "
        + ("data/discord-feed.json updated." if changed else "no changes.")
    )
    return 0


if __name__ == "__main__":
    sys.exit(run(repo_root_from(__file__)))
