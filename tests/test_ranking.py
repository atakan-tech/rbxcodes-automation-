import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from rbxlib.ranking import (  # noqa: E402
    append_snapshot,
    build_monthly_top,
    prune_snapshots,
)
from rbxlib.schema import validate_monthly_top  # noqa: E402


GAMES = [
    {
        "universeId": 1,
        "placeId": 11,
        "slug": "alpha",
        "name": "Alpha",
    },
    {
        "universeId": 2,
        "placeId": 22,
        "slug": "beta",
        "name": "Beta",
    },
    {
        "universeId": 3,
        "placeId": 33,
        "slug": "gamma",
        "name": "Gamma",
    },
]


class SnapshotTests(unittest.TestCase):
    def test_prunes_snapshots_older_than_45_days(self):
        snapshots = [
            {"date": "2026-10-31", "visits": {"1": 1}},
            {"date": "2026-11-02", "visits": {"1": 2}},
            {"date": "2026-11-03", "visits": {"1": 3}},
            {"date": "2026-12-17", "visits": {"1": 4}},
        ]
        kept = prune_snapshots(snapshots, today="2026-12-17", retention_days=45)
        self.assertEqual([item["date"] for item in kept], ["2026-11-02", "2026-11-03", "2026-12-17"])

    def test_same_day_snapshot_is_replaced(self):
        existing = [{"date": "2026-12-17", "visits": {"1": 10}}]
        updated = append_snapshot(existing, "2026-12-17", {1: 12, 2: 5})
        self.assertEqual(len(updated), 1)
        self.assertEqual(updated[0]["visits"], {"1": 12, "2": 5})

    def test_appends_a_new_day_in_date_order(self):
        existing = [{"date": "2026-12-16", "visits": {"1": 10}}]
        updated = append_snapshot(existing, "2026-12-17", {1: 11})
        self.assertEqual([item["date"] for item in updated], ["2026-12-16", "2026-12-17"])


class RankingTests(unittest.TestCase):
    def test_thirty_day_growth_available_delta_and_total_visits_fallback(self):
        snapshots = [
            {"date": "2026-11-01", "visits": {"1": 100}},
            {"date": "2026-11-20", "visits": {"1": 140}},
            {"date": "2026-12-01", "visits": {"1": 150, "2": 10}},
            {"date": "2026-12-17", "visits": {"1": 180, "2": 25, "3": 999}},
        ]
        document = build_monthly_top(
            snapshots,
            GAMES,
            icons={1: "https://cdn.example/1.png"},
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
            window_days=30,
            top_n=50,
            generated_at="2026-12-17T20:00:00Z",
        )
        by_slug = {game["slug"]: game for game in document["games"]}
        self.assertEqual(document["basis"], "30-day")
        self.assertEqual(document["historyDays"], 46)
        self.assertEqual(document["windowDays"], 30)
        self.assertEqual(by_slug["alpha"]["visitsGrowth"], 80)
        self.assertEqual(by_slug["alpha"]["growthBasis"], "30-day")
        self.assertEqual(by_slug["alpha"]["historyDays"], 46)
        self.assertEqual(by_slug["alpha"]["visits"], 180)
        self.assertEqual(by_slug["beta"]["visitsGrowth"], 15)
        self.assertEqual(by_slug["beta"]["growthBasis"], "available-delta")
        self.assertEqual(by_slug["beta"]["historyDays"], 16)
        self.assertIsNone(by_slug["gamma"]["visitsGrowth"])
        self.assertEqual(by_slug["gamma"]["growthBasis"], "total-visits")
        self.assertEqual(by_slug["gamma"]["historyDays"], 0)
        self.assertEqual(
            [game["slug"] for game in document["games"]],
            ["alpha", "beta", "gamma"],
        )
        self.assertEqual([game["rank"] for game in document["games"]], [1, 2, 3])
        self.assertNotIn("playing", json.dumps(document))
        self.assertEqual(validate_monthly_top(document), [])

    def test_single_snapshot_ranks_by_total_visits_without_a_fake_delta(self):
        snapshots = [{"date": "2026-12-17", "visits": {"1": 10, "2": 50, "3": 30}}]
        document = build_monthly_top(
            snapshots,
            GAMES,
            icons={},
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
            window_days=30,
            top_n=2,
            generated_at="2026-12-17T20:00:00Z",
        )
        self.assertEqual(document["basis"], "total-visits")
        self.assertEqual(document["historyDays"], 0)
        self.assertEqual([game["slug"] for game in document["games"]], ["beta", "gamma"])
        self.assertTrue(all(game["visitsGrowth"] is None for game in document["games"]))
        self.assertIn("not estimated", document["basisNote"].lower())

    def test_short_history_uses_available_delta_for_every_game(self):
        snapshots = [
            {"date": "2026-12-10", "visits": {"1": 10, "2": 40}},
            {"date": "2026-12-17", "visits": {"1": 25, "2": 45}},
        ]
        document = build_monthly_top(
            snapshots,
            GAMES[:2],
            icons={},
            site_base="https://rbxcodes.online",
            game_path="/codes/{slug}",
            window_days=30,
            top_n=50,
            generated_at="2026-12-17T20:00:00Z",
        )
        self.assertEqual(document["basis"], "available-delta")
        self.assertEqual(document["historyDays"], 7)
        self.assertEqual(document["games"][0]["slug"], "alpha")
        self.assertEqual(document["games"][0]["visitsGrowth"], 15)
        self.assertEqual(document["games"][0]["growthBasis"], "available-delta")
        self.assertNotIn("30-day figure", document["basisNote"])
        self.assertIn("30", document["basisNote"])


if __name__ == "__main__":
    unittest.main()
