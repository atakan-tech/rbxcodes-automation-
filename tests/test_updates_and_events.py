import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from rbxlib.events import parse_virtual_events  # noqa: E402
from rbxlib.http import HttpError  # noqa: E402
from rbxlib.schema import validate_live_events, validate_updates  # noqa: E402
from rbxlib.updates import build_update_feed, collect_game_rows, summarize_description  # noqa: E402


NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)

CATALOG = {
    994732206: {
        "universeId": 994732206,
        "placeId": 2753915549,
        "slug": "blox-fruits",
        "name": "Blox Fruits",
    },
    383310974: {
        "universeId": 383310974,
        "placeId": 920587237,
        "slug": "adopt-me",
        "name": "Adopt Me!",
    },
}


class SummaryTests(unittest.TestCase):
    def test_extracts_changelog_section_from_description(self):
        text = "\n".join(
            [
                "Welcome to the game.",
                "",
                "Update:",
                "- New island",
                "- Fixed pets",
                "",
                "Join our group.",
            ]
        )
        summary = summarize_description(text)
        self.assertIn("New island", summary)
        self.assertIn("Fixed pets", summary)
        self.assertNotIn("Welcome to the game.", summary)
        self.assertNotIn("Join our group.", summary)

    def test_uses_description_excerpt_when_no_changelog_heading(self):
        text = "Adopt and raise pets.\nChristmas event is live."
        summary = summarize_description(text)
        self.assertIn("Adopt and raise pets.", summary)
        self.assertIn("Christmas event is live.", summary)

    def test_empty_description_stays_empty(self):
        self.assertEqual(summarize_description(""), "")
        self.assertEqual(summarize_description(None), "")


class UpdateFeedTests(unittest.TestCase):
    def test_timestamp_change_records_previous_and_sorts_newest_first(self):
        previous = [
            {
                "universeId": 994732206,
                "placeId": 2753915549,
                "slug": "blox-fruits",
                "name": "Blox Fruits",
                "updatedAt": "2026-01-01T00:00:00.000Z",
                "previousUpdatedAt": None,
                "summary": "Old notes",
                "iconUrl": "https://cdn.example/old.png",
                "robloxUrl": "https://www.roblox.com/games/2753915549",
                "rbxcodesUrl": "https://rbxcodes.online/codes/blox-fruits",
            }
        ]
        rows = {
            994732206: {
                "id": 994732206,
                "rootPlaceId": 2753915549,
                "name": "Blox Fruits",
                "description": "Update:\nDragon rework",
                "updated": "2026-12-09T05:39:32.674Z",
                "playing": 200000,
            },
            383310974: {
                "id": 383310974,
                "rootPlaceId": 920587237,
                "name": "[DAY 17] Adopt Me!",
                "description": "Adopt and raise pets.",
                "updated": "2026-12-17T17:56:43.522Z",
                "playing": 400000,
            },
        }
        feed = build_update_feed(
            previous,
            rows,
            CATALOG,
            icons={994732206: "https://cdn.example/bf.png", 383310974: "https://cdn.example/am.png"},
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
            fetched_ids={994732206, 383310974},
        )
        self.assertEqual([item["slug"] for item in feed], ["adopt-me", "blox-fruits"])
        blox = feed[1]
        self.assertEqual(blox["previousUpdatedAt"], "2026-01-01T00:00:00.000Z")
        self.assertEqual(blox["updatedAt"], "2026-12-09T05:39:32.674Z")
        self.assertIn("Dragon rework", blox["summary"])
        self.assertEqual(blox["rbxcodesUrl"], "https://rbxcodes.online/codes/blox-fruits")
        self.assertEqual(blox["robloxUrl"], "https://www.roblox.com/games/2753915549")
        self.assertNotIn("playing", blox)
        adopt = feed[0]
        self.assertIsNone(adopt["previousUpdatedAt"])
        self.assertEqual(validate_updates({"generatedAt": "t", "updates": feed}), [])

    def test_unchanged_timestamp_keeps_existing_summary(self):
        previous = [
            {
                "universeId": 994732206,
                "placeId": 2753915549,
                "slug": "blox-fruits",
                "name": "Blox Fruits",
                "updatedAt": "2026-12-09T05:39:32.674Z",
                "previousUpdatedAt": "2026-01-01T00:00:00.000Z",
                "summary": "Update:\nDragon rework",
                "iconUrl": "https://cdn.example/old.png",
                "robloxUrl": "https://www.roblox.com/games/2753915549",
                "rbxcodesUrl": "https://rbxcodes.online/codes/blox-fruits",
            }
        ]
        rows = {
            994732206: {
                "id": 994732206,
                "rootPlaceId": 2753915549,
                "name": "Blox Fruits",
                "description": "A brand new description that is not a detected update.",
                "updated": "2026-12-09T05:39:32.674Z",
            }
        }
        feed = build_update_feed(
            previous,
            rows,
            CATALOG,
            icons={994732206: "https://cdn.example/new.png"},
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
            fetched_ids={994732206},
        )
        self.assertEqual(feed[0]["summary"], "Update:\nDragon rework")
        self.assertEqual(feed[0]["iconUrl"], "https://cdn.example/new.png")

    def test_failed_fetch_keeps_previous_entry(self):
        previous = [
            {
                "universeId": 994732206,
                "placeId": 2753915549,
                "slug": "blox-fruits",
                "name": "Blox Fruits",
                "updatedAt": "2026-12-09T05:39:32.674Z",
                "previousUpdatedAt": None,
                "summary": "Kept",
                "iconUrl": "",
                "robloxUrl": "https://www.roblox.com/games/2753915549",
                "rbxcodesUrl": "https://rbxcodes.online/codes/blox-fruits",
            }
        ]
        feed = build_update_feed(
            previous,
            {},
            CATALOG,
            icons={},
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
            fetched_ids=set(),
        )
        self.assertEqual(feed, previous)


class CollectRowsTests(unittest.TestCase):
    def test_one_failing_batch_does_not_drop_the_other(self):
        class Client:
            def get_json(self, url):
                if "111" in url:
                    raise HttpError(500, url, "unavailable")
                return {
                    "data": [
                        {"id": 2, "name": "Ok", "description": "", "updated": "2026-12-01T00:00:00.000Z"}
                    ]
                }

        rows = collect_game_rows(Client(), [111, 2], batch_size=1)
        self.assertEqual(set(rows), {2})
        self.assertEqual(rows[2]["name"], "Ok")


class EventTests(unittest.TestCase):
    def test_keeps_live_and_upcoming_and_sorts_by_start(self):
        payload = {
            "data": [
                {
                    "id": "100",
                    "title": "Ended party",
                    "description": "over",
                    "eventStatus": "active",
                    "eventTime": {
                        "startUtc": "2026-12-01T00:00:00+00:00",
                        "endUtc": "2026-12-02T00:00:00+00:00",
                    },
                },
                {
                    "id": "200",
                    "title": "Live now",
                    "description": "happening",
                    "eventStatus": "active",
                    "eventTime": {
                        "startUtc": "2026-12-17T18:00:00+00:00",
                        "endUtc": "2026-12-18T18:00:00+00:00",
                    },
                },
                {
                    "id": "300",
                    "title": "Next week",
                    "description": "soon",
                    "eventStatus": "active",
                    "eventTime": {
                        "startUtc": "2026-12-20T15:00:00+00:00",
                        "endUtc": "2026-12-21T15:00:00+00:00",
                    },
                },
                {
                    "id": "400",
                    "title": "Cancelled",
                    "description": "nope",
                    "eventStatus": "cancelled",
                    "eventTime": {
                        "startUtc": "2026-12-17T18:00:00+00:00",
                        "endUtc": "2026-12-18T18:00:00+00:00",
                    },
                },
                {"id": "500", "title": "Broken", "eventStatus": "active"},
            ]
        }
        events = parse_virtual_events(
            payload,
            game=CATALOG[994732206],
            now=NOW,
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
        )
        self.assertEqual([event["eventId"] for event in events], ["200", "300"])
        self.assertEqual(events[0]["eventStatus"], "active")
        self.assertEqual(events[1]["eventStatus"], "upcoming")
        self.assertEqual(events[0]["slug"], "blox-fruits")
        self.assertEqual(events[0]["gameName"], "Blox Fruits")
        self.assertEqual(events[0]["eventUrl"], "https://www.roblox.com/events/200")
        self.assertEqual(events[0]["rbxcodesUrl"], "https://rbxcodes.online/codes/blox-fruits")
        self.assertEqual(
            validate_live_events({"generatedAt": "t", "events": events}),
            [],
        )

    def test_bad_payload_returns_empty(self):
        self.assertEqual(
            parse_virtual_events(
                None,
                game=CATALOG[994732206],
                now=NOW,
                site_base="https://rbxcodes.online",
                game_path="/codes/{slug}",
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
