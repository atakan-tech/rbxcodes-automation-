import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "social"))

import run_x_pinterest as mod  # noqa: E402


class PinterestUniverseIdTest(unittest.TestCase):
    def test_filters_missing_empty_and_invalid(self):
        games = [
            {"slug": "ok", "universeId": 123},
            {"slug": "ok-str", "universeId": "456"},
            {"slug": "nfl-universe-football"},
            {"slug": "empty", "universeId": ""},
            {"slug": "none", "universeId": None},
            {"slug": "zero", "universeId": 0},
            {"slug": "bad", "universeId": "abc"},
        ]
        kept = mod.filter_games_with_universe_id(games)
        self.assertEqual([g["slug"] for g in kept], ["ok", "ok-str"])


if __name__ == "__main__":
    unittest.main()
