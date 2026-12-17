import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import discord_feed  # noqa: E402


def follow(mid, label="Adopt Me! #announcements"):
    return {
        "id": mid,
        "type": 12,
        "timestamp": "2026-12-17T21:03:37.288000+00:00",
        "author": {"username": "atakan881"},
        "content": label,
        "embeds": [],
        "message_reference": {"channel_id": "602277125105385475", "guild_id": "602275027802652673"},
    }


def announcement(mid, content, author="Adopt Me!", embeds=None, edited=None):
    return {
        "id": mid,
        "type": 0,
        "timestamp": "2026-12-17T22:00:00.000000+00:00",
        "edited_timestamp": edited,
        "author": {"username": author, "bot": True},
        "webhook_id": "123",
        "content": content,
        "embeds": embeds or [],
    }


class DiscordFeedTests(unittest.TestCase):
    def test_follow_confirmations_are_not_items(self):
        doc, new = discord_feed.merge_document({}, [follow("10"), follow("11")], "c", "now")
        self.assertEqual(doc["items"], [])
        self.assertEqual(len(doc["followedChannels"]), 2)
        self.assertEqual(doc["followedChannels"][0]["guildName"], "Adopt Me!")
        self.assertEqual(doc["followedChannels"][0]["channelName"], "announcements")
        self.assertEqual(doc["lastMessageId"], "11")
        self.assertEqual(new, 0)

    def test_announcement_and_codes_are_kept(self):
        msg = announcement(
            "20",
            "**New update!**\nCode: WINTERPETS - free pet",
            embeds=[{"title": "Patch", "description": "Use code SNOWDAY for 100 coins"}],
        )
        doc, new = discord_feed.merge_document({}, [follow("10"), msg], "c", "now")
        self.assertEqual(new, 1)
        self.assertEqual(len(doc["items"]), 1)
        item = doc["items"][0]
        self.assertEqual(item["source"], "Adopt Me!")
        self.assertEqual(item["timestamp"], "2026-12-17T22:00:00Z")
        codes = {c["code"] for c in doc["detectedCodes"]}
        self.assertIn("WINTERPETS", codes)
        self.assertIn("SNOWDAY", codes)

    def test_empty_messages_are_skipped_but_cursor_advances(self):
        doc, _ = discord_feed.merge_document({}, [announcement("30", "")], "c", "now")
        self.assertEqual(doc["items"], [])
        self.assertEqual(doc["lastMessageId"], "30")

    def test_incremental_merge_dedupes(self):
        first, _ = discord_feed.merge_document({}, [announcement("20", "Code: ABC123")], "c", "now")
        second, new = discord_feed.merge_document(first, [announcement("20", "Code: ABC123")], "c", "later")
        self.assertEqual(new, 0)
        self.assertEqual(len(second["items"]), 1)
        self.assertEqual(len(second["detectedCodes"]), 1)

    def test_items_are_capped(self):
        msgs = [announcement(str(1000 + i), f"Update {i}") for i in range(130)]
        doc, _ = discord_feed.merge_document({}, msgs, "c", "now")
        self.assertEqual(len(doc["items"]), discord_feed.MAX_ITEMS)
        self.assertEqual(doc["items"][-1]["id"], "1129")

    def test_edited_message_updates_item(self):
        doc, _ = discord_feed.merge_document({}, [announcement("40", "Code: OLDCODE")], "c", "now")
        edited = announcement("40", "Code: NEWCODE", edited="2026-12-17T23:00:00.000000+00:00")
        discord_feed.refresh_edited(doc["items"], [edited])
        self.assertEqual(doc["items"][0]["content"], "Code: NEWCODE")
        detected = discord_feed.derive_detected(doc, doc)
        self.assertEqual([d["code"] for d in detected], ["NEWCODE"])

    def test_fetch_pages_forward(self):
        pages = {
            "200": [{"id": str(i)} for i in range(300, 200, -1)],
            "300": [{"id": str(i)} for i in range(320, 300, -1)],
        }

        def getter(path, token):
            after = None
            if "after=" in path:
                after = path.split("after=")[1].split("&")[0]
            return pages.get(after, [])

        msgs = discord_feed.fetch_messages("c", "t", "200", getter=getter)
        self.assertEqual(len(msgs), 120)
        self.assertEqual(msgs[0]["id"], "201")
        self.assertEqual(msgs[-1]["id"], "320")


if __name__ == "__main__":
    unittest.main()
