import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "social"))

from captions import instagram_feed_caption, pinterest_caption, tiktok_caption, x_caption  # noqa: E402
from games import (  # noqa: E402
    last_posted_at_from_instagram_state,
    last_posted_at_from_tiktok_state,
    posted_codes_from_instagram_state,
    posted_codes_from_tiktok_state,
    posted_codes_from_x_state,
    select_games,
)
from privacy import assert_public_text, contains_private_details  # noqa: E402


def game(slug, codes, name=None):
    return {
        "slug": slug,
        "name": name or slug.replace("-", " ").title(),
        "codes": [{"code": c, "reward": ""} for c in codes],
        "activeCount": len(codes),
        "url": f"https://rbxcodes.online/codes/{slug}",
    }


class SelectionTests(unittest.TestCase):
    def test_requires_three_codes_and_one_new_code(self):
        games = [
            game("alpha", ["A1", "A2"]),
            game("bravo", ["B1", "B2", "B3"]),
            game("charlie", ["C1", "C2", "C3", "C4"]),
        ]
        posted = posted_codes_from_x_state({"bravo": ["B1", "B2", "B3"], "charlie": ["C1"]})
        selected = select_games(games, posted, min_codes=3, require_new=True)
        self.assertEqual([g["slug"] for g in selected], ["charlie"])
        self.assertEqual(selected[0]["newCodes"], ["C2", "C3", "C4"])

    def test_tiktok_and_instagram_seven_day_cooldown(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        games = [game("fisch", ["A", "B", "C"]), game("rivals", ["D", "E", "F"])]
        tiktok_state = {
            "posts": [
                {
                    "slug": "fisch",
                    "codes": ["A"],
                    "dueAt": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            ]
        }
        selected = select_games(
            games,
            posted_codes_from_tiktok_state(tiktok_state),
            cooldown_days=7,
            last_posted=last_posted_at_from_tiktok_state(tiktok_state),
            now=now,
        )
        self.assertEqual([g["slug"] for g in selected], ["rivals"])

        ig_state = {"fisch": {"codes": ["A"], "postedAt": (now - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")}}
        selected_ig = select_games(
            games,
            posted_codes_from_instagram_state(ig_state),
            cooldown_days=7,
            last_posted=last_posted_at_from_instagram_state(ig_state),
            now=now,
        )
        self.assertEqual([g["slug"] for g in selected_ig], ["fisch", "rivals"])

    def test_captions_stay_public_and_x_fits_limit(self):
        item = game("blox-fruits", ["EASTEREXP", "KITT_RESET", "SUB2"], name="Blox Fruits")
        for text in (
            x_caption(item),
            pinterest_caption(item),
            tiktok_caption(item),
            instagram_feed_caption([item]),
        ):
            self.assertFalse(contains_private_details(text))
            self.assertNotIn("@", text)
        self.assertLessEqual(len(x_caption(item)), 280)
        self.assertNotIn("rbxcodes.online", x_caption(item))
        self.assertNotIn("http", x_caption(item))

    def test_numeric_roblox_ids_are_not_private_details(self):
        for roblox_id in ("103976786559083", "10011797171"):
            self.assertFalse(contains_private_details(roblox_id))
            self.assertEqual(assert_public_text(roblox_id, label="Roblox ID"), roblox_id)

        item = game(
            "outfit-ids",
            ["103976786559083", "10011797171", "SUB2"],
            name="Outfit IDs",
        )
        for text in (x_caption(item), pinterest_caption(item)):
            self.assertFalse(contains_private_details(text))
            self.assertEqual(assert_public_text(text), text)
        self.assertIn("103976786559083", pinterest_caption(item))
        self.assertIn("10011797171", pinterest_caption(item))

        newline_ids = "Outfit 103976786559083\nSound 10011797171"
        self.assertFalse(contains_private_details(newline_ids))
        self.assertEqual(assert_public_text(newline_ids), newline_ids)

    def test_emails_and_phone_numbers_are_blocked(self):
        blocked = (
            "kontakt@example.com",
            "+49 170 1234567",
            "0176 12345678",
            "06172-123456",
            "(555) 123-4567",
        )
        for value in blocked:
            self.assertTrue(contains_private_details(value), value)
            with self.assertRaises(ValueError):
                assert_public_text(value, label="caption")

        item = game("blox-fruits", ["EASTEREXP", "KITT_RESET", "SUB2"], name="Blox Fruits")
        for secret in blocked:
            dirty_item = dict(item)
            dirty_item["name"] = f"{item['name']} {secret}"
            with self.assertRaises(ValueError):
                x_caption(dirty_item)
            with self.assertRaises(ValueError):
                pinterest_caption(dirty_item)
