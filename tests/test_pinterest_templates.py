import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "social"))

from captions import PINTEREST_TEMPLATES, pinterest_caption, pinterest_title  # noqa: E402

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
BANNED = ("verified in-game", "free robux", "verified", "working")


def game(name, reward="", codes=("SUB2", "XMAS26", "GIFT"), slug="blox-fruits", url=None):
    return {
        "slug": slug,
        "name": name,
        "codes": [{"code": c, "reward": reward} for c in codes],
        "url": url or f"https://rbxcodes.online/codes/{slug}",
    }


class PinterestTemplateTests(unittest.TestCase):
    def check(self, item):
        for i in range(len(PINTEREST_TEMPLATES)):
            title = pinterest_title(item, NOW, index=i)
            desc = pinterest_caption(item, NOW, index=i)
            self.assertLessEqual(len(title), 70, title)
            self.assertLessEqual(len(desc), 220, desc)
            self.assertIn("utm_source=pinterest", desc)
            self.assertNotIn("src=pin", desc)
            self.assertTrue(desc.endswith("utm_source=pinterest"), desc)
            for text in (title, desc):
                for bad in BANNED:
                    self.assertNotIn(bad, text.lower(), text)
        return title, desc

    def test_normal_game(self):
        item = game("Blox Fruits", reward="2x XP for 20 minutes")
        self.check(item)
        self.assertEqual(pinterest_title(item, NOW, index=0), "Blox Fruits Codes (December 2026)")
        desc = pinterest_caption(item, NOW, index=0)
        self.assertIn("Top: SUB2 (2x XP for 20 minutes).", desc)
        self.assertIn("https://rbxcodes.online/codes/blox-fruits?utm_source=pinterest", desc)

    def test_long_name_and_reward(self):
        item = game(
            "Super Ultra Mega Extremely Long Roblox Adventure Simulator Tycoon Deluxe Edition",
            reward="5000 gems, 3 legendary pet eggs, a mythic sword skin and a double luck boost for 30 minutes",
            slug="super-long-game",
        )
        self.check(item)
        self.assertNotIn("legendary pet eggs", pinterest_caption(item, NOW, index=0))

    def test_existing_src_param_is_replaced(self):
        item = game("Rivals", url="https://rbxcodes.online/codes/rivals?src=pin")
        desc = pinterest_caption(item, NOW, index=3)
        self.assertIn("/codes/rivals?utm_source=pinterest", desc)
        self.assertNotIn("src=pin", desc)


if __name__ == "__main__":
    unittest.main()
