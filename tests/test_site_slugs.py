import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "social"))
os.environ["RBX_SITE_SLUGS_OFFLINE"] = "1"
import site_slugs as ss  # noqa: E402

KNOWN = {"hide-and-block", "hide-or-oof", "dead-spells", "throw-meteor-for-aliens", "blox-fruits", "dead-rails"}


class SiteSlugTests(unittest.TestCase):
    def setUp(self):
        ss.set_known_slugs(KNOWN)

    def tearDown(self):
        ss.set_known_slugs(None)

    def test_worker_slugify(self):
        self.assertEqual(ss.site_slugify("[🎄2] Hide & Block⛏️"), "hide-and-block")

    def test_stale_slugs_map(self):
        self.assertEqual(ss.canonical_slug("2-hide-block"), "hide-and-block")
        self.assertEqual(ss.canonical_slug("dead-spells-christmas-part-3", "✨Dead Spells✨ [🎄 CHRISTMAS PART 4 🎄]"), "dead-spells")
        self.assertEqual(ss.canonical_slug("throw-meteor-for-aliens"), "throw-meteor-for-aliens")

    def test_unknown_stays(self):
        self.assertEqual(ss.canonical_slug("totally-other-game"), "totally-other-game")

    def test_fix_url_keeps_query_and_lang(self):
        self.assertEqual(ss.fix_url("https://rbxcodes.online/de/codes/2-hide-block?utm_source=x"), "https://rbxcodes.online/de/codes/hide-and-block?utm_source=x")

    def test_offline_empty_is_passthrough(self):
        ss.set_known_slugs(set())
        self.assertEqual(ss.canonical_slug("2-hide-block"), "2-hide-block")


if __name__ == "__main__":
    unittest.main()
