"""Unit tests for trending Roblox game discovery and catalog deduplication."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from rbxlib.discovery import (  # noqa: E402
    KnownGames,
    active_codes_from_description,
    apply_discoveries,
    collect_candidates,
    is_spam_name,
    load_known_games,
    parse_explore_sorts,
    parse_omni_search,
    qualify_games,
    slugify,
    unique_slug,
)
from rbxlib.schema import validate_changelog, validate_codes_document  # noqa: E402


def _write_repo(root: Path) -> None:
    (root / "config").mkdir(parents=True)
    (root / "data").mkdir(parents=True)
    catalog = {
        "curatedCount": 1,
        "totalCount": 2,
        "games": [
            {
                "universeId": 994732206,
                "placeId": 2753915549,
                "slug": "blox-fruits",
                "name": "Blox Fruits",
                "curated": True,
            },
            {
                "universeId": 5750914919,
                "placeId": 16732694052,
                "slug": "fisch",
                "name": "Fisch",
                "curated": False,
            },
        ],
    }
    (root / "config" / "games-catalog.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8"
    )
    (root / "data" / "registry-slugs.json").write_text(
        json.dumps({"994732206": "blox-fruits", "5750914919": "fisch", "111": "legacy-alias"}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    (root / "data" / "games-slugs.json").write_text(
        json.dumps(
            {
                "updatedAt": "2026-12-01T00:00:00Z",
                "count": 3,
                "slugs": ["blox-fruits", "fisch", "legacy-alias"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "data" / "codes.json").write_text(
        json.dumps({"generatedAt": "2026-12-01T00:00:00Z", "checkedGames": {}, "codes": []}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    (root / "data" / "codes-changelog.json").write_text(
        json.dumps({"generatedAt": "2026-12-01T00:00:00Z", "discovered": [], "removed": []}, indent=2)
        + "\n",
        encoding="utf-8",
    )


class SlugAndSpamTests(unittest.TestCase):
    def test_slugify_strips_emoji_and_punctuation(self):
        self.assertEqual(slugify("🎄 Dandy's World [Christmas]"), "dandys-world-christmas")
        self.assertEqual(slugify("Adopt Me!"), "adopt-me")

    def test_spam_code_hub_names_are_rejected(self):
        self.assertTrue(is_spam_name("Free Roblox Codes Hub"))
        self.assertTrue(is_spam_name("UGC Promo Codes"))
        self.assertTrue(is_spam_name("Freeze for UGC"))
        self.assertFalse(is_spam_name("Steal a Brainrot"))


class DedupTests(unittest.TestCase):
    def setUp(self):
        self.known = KnownGames.from_records(
            catalog_games=[
                {
                    "universeId": 994732206,
                    "placeId": 2753915549,
                    "slug": "blox-fruits",
                    "name": "Blox Fruits",
                }
            ],
            registry={"994732206": "blox-fruits", "42": "legacy-alias"},
            slugs=["blox-fruits", "legacy-alias", "fisch"],
        )

    def test_matches_universe_place_slug_and_normalized_name(self):
        self.assertTrue(self.known.contains(universe_id=994732206))
        self.assertTrue(self.known.contains(place_id=2753915549))
        self.assertTrue(self.known.contains(slug="blox-fruits"))
        self.assertTrue(self.known.contains(name="[UPD] Blox Fruits!"))
        self.assertTrue(self.known.contains(slug="legacy-alias"))
        self.assertTrue(self.known.contains(universe_id=42))
        self.assertFalse(self.known.contains(universe_id=1, place_id=2, slug="new-game", name="New Game"))

    def test_unique_slug_avoids_existing_aliases(self):
        self.assertEqual(unique_slug("Fisch", self.known, universe_id=99), "fisch-99")
        self.assertEqual(unique_slug("Brand New", self.known, universe_id=99), "brand-new")


class CodeQualificationTests(unittest.TestCase):
    def test_keeps_only_active_labeled_codes(self):
        codes = active_codes_from_description(
            "Welcome!\nCode: FREEPETS - a free pet\nExpired Codes\nOLDONE - nothing\n"
        )
        self.assertEqual([item["code"] for item in codes], ["FREEPETS"])
        self.assertEqual(codes[0]["status"], "active")

    def test_plain_prose_without_a_code_stays_empty(self):
        self.assertEqual(active_codes_from_description("Join our Discord for codes later."), [])


class SourceParseTests(unittest.TestCase):
    def test_explore_sorts_keep_trending_and_rising_games(self):
        payload = {
            "sorts": [
                {
                    "sortId": "top-trending",
                    "contentType": "Games",
                    "games": [
                        {
                            "universeId": 10,
                            "rootPlaceId": 20,
                            "name": "Rising Sim",
                            "playerCount": 1200,
                            "isSponsored": False,
                        },
                        {
                            "universeId": 11,
                            "rootPlaceId": 21,
                            "name": "Sponsored Ad",
                            "playerCount": 9999,
                            "isSponsored": True,
                        },
                    ],
                },
                {
                    "sortId": "filters_v5",
                    "contentType": "Filters",
                    "games": [],
                },
            ]
        }
        games = parse_explore_sorts(payload)
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["universeId"], 10)
        self.assertEqual(games[0]["placeId"], 20)
        self.assertEqual(games[0]["source"], "roblox-explore:top-trending")

    def test_omni_search_reads_game_contents(self):
        payload = {
            "searchResults": [
                {
                    "contentGroupType": "Game",
                    "contents": [
                        {
                            "universeId": 30,
                            "rootPlaceId": 40,
                            "name": "Code Quest",
                            "playerCount": 800,
                        }
                    ],
                }
            ]
        }
        games = parse_omni_search(payload, source="roblox-search:codes")
        self.assertEqual(games[0]["universeId"], 30)
        self.assertEqual(games[0]["source"], "roblox-search:codes")


class QualifyAndApplyTests(unittest.TestCase):
    def test_rejects_known_spam_and_zero_code_games_and_honors_cap(self):
        known = KnownGames.from_records(
            catalog_games=[
                {
                    "universeId": 1,
                    "placeId": 10,
                    "slug": "known-game",
                    "name": "Known Game",
                }
            ],
            registry={},
            slugs=["known-game"],
        )
        candidates = [
            {
                "universeId": 1,
                "placeId": 10,
                "name": "Known Game",
                "playerCount": 5000,
                "source": "roblox-explore:top-trending",
            },
            {
                "universeId": 2,
                "placeId": 20,
                "name": "Free Codes Hub",
                "playerCount": 4000,
                "source": "roblox-explore:top-trending",
            },
            {
                "universeId": 3,
                "placeId": 30,
                "name": "No Codes Yet",
                "playerCount": 3000,
                "source": "roblox-explore:up-and-coming",
            },
            {
                "universeId": 4,
                "placeId": 40,
                "name": "Hot New Sim",
                "playerCount": 2500,
                "source": "roblox-explore:up-and-coming",
            },
            {
                "universeId": 5,
                "placeId": 50,
                "name": "Also Rising",
                "playerCount": 1500,
                "source": "roblox-explore:top-trending",
            },
        ]
        descriptions = {
            1: {"id": 1, "rootPlaceId": 10, "name": "Known Game", "description": "Code: OLDCODE"},
            2: {"id": 2, "rootPlaceId": 20, "name": "Free Codes Hub", "description": "Code: HUBCODE"},
            3: {"id": 3, "rootPlaceId": 30, "name": "No Codes Yet", "description": "Have fun!"},
            4: {
                "id": 4,
                "rootPlaceId": 40,
                "name": "Hot New Sim",
                "description": "Use code HOTSIM for 50 coins",
            },
            5: {
                "id": 5,
                "rootPlaceId": 50,
                "name": "Also Rising",
                "description": "Code: RISEUP - 10 gems",
            },
        }
        selected = qualify_games(candidates, descriptions, known, max_games=1)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["universeId"], 4)
        self.assertEqual(selected[0]["slug"], "hot-new-sim")
        self.assertEqual(selected[0]["codes"][0]["code"], "HOTSIM")
        self.assertNotIn("playing", selected[0])

    def test_apply_writes_catalog_registries_and_active_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo(root)
            selected = [
                {
                    "universeId": 777,
                    "placeId": 888,
                    "slug": "hot-new-sim",
                    "name": "Hot New Sim",
                    "curated": False,
                    "codes": [
                        {
                            "code": "HOTSIM",
                            "reward": "50 coins",
                            "status": "active",
                        }
                    ],
                    "sourceUrl": "https://www.roblox.com/games/888",
                }
            ]
            result = apply_discoveries(root, selected, now="2026-12-20T15:00:00Z")
            self.assertEqual(result["added"], 1)

            catalog = json.loads((root / "config" / "games-catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["totalCount"], 3)
            self.assertEqual(catalog["games"][1]["slug"], "hot-new-sim")
            self.assertFalse(catalog["games"][1]["curated"])
            self.assertEqual(catalog["games"][2]["slug"], "fisch")

            registry = json.loads((root / "data" / "registry-slugs.json").read_text(encoding="utf-8"))
            self.assertEqual(registry["777"], "hot-new-sim")

            slugs = json.loads((root / "data" / "games-slugs.json").read_text(encoding="utf-8"))
            self.assertIn("hot-new-sim", slugs["slugs"])
            self.assertEqual(slugs["count"], 4)

            codes = json.loads((root / "data" / "codes.json").read_text(encoding="utf-8"))
            self.assertEqual(validate_codes_document(codes), [])
            self.assertEqual(codes["codes"][0]["code"], "HOTSIM")
            self.assertEqual(codes["codes"][0]["status"], "active")
            self.assertEqual(codes["codes"][0]["gameSlug"], "hot-new-sim")

            changelog = json.loads((root / "data" / "codes-changelog.json").read_text(encoding="utf-8"))
            self.assertEqual(validate_changelog(changelog), [])
            self.assertEqual(changelog["discovered"][0]["code"], "HOTSIM")

    def test_apply_is_idempotent_for_already_known_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo(root)
            selected = [
                {
                    "universeId": 994732206,
                    "placeId": 2753915549,
                    "slug": "blox-fruits",
                    "name": "Blox Fruits",
                    "curated": False,
                    "codes": [{"code": "FREEPETS", "reward": "", "status": "active"}],
                    "sourceUrl": "https://www.roblox.com/games/2753915549",
                }
            ]
            result = apply_discoveries(root, selected, now="2026-12-20T15:00:00Z")
            self.assertEqual(result["added"], 0)
            catalog = json.loads((root / "config" / "games-catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["totalCount"], 2)


class CollectCandidatesTests(unittest.TestCase):
    def test_source_failures_are_skipped_without_raising(self):
        class BoomClient:
            def get_json(self, url):
                raise RuntimeError("network down")

            def pause_between(self):
                return None

        games, errors = collect_candidates(BoomClient(), search_queries=["codes"])
        self.assertEqual(games, [])
        self.assertTrue(errors)

    def test_merges_explore_and_search_without_duplicates(self):
        class FixtureClient:
            def get_json(self, url):
                if "get-sorts" in url:
                    return {
                        "sorts": [
                            {
                                "sortId": "up-and-coming",
                                "contentType": "Games",
                                "games": [
                                    {
                                        "universeId": 9,
                                        "rootPlaceId": 90,
                                        "name": "Rising",
                                        "playerCount": 100,
                                        "isSponsored": False,
                                    }
                                ],
                            }
                        ]
                    }
                return {
                    "searchResults": [
                        {
                            "contentGroupType": "Game",
                            "contents": [
                                {
                                    "universeId": 9,
                                    "rootPlaceId": 90,
                                    "name": "Rising",
                                    "playerCount": 150,
                                },
                                {
                                    "universeId": 8,
                                    "rootPlaceId": 80,
                                    "name": "Search Hit",
                                    "playerCount": 70,
                                },
                            ],
                        }
                    ]
                }

            def pause_between(self):
                return None

        games, errors = collect_candidates(FixtureClient(), search_queries=["codes"])
        self.assertEqual(errors, [])
        by_id = {game["universeId"]: game for game in games}
        self.assertEqual(set(by_id), {8, 9})
        self.assertEqual(by_id[9]["playerCount"], 150)


class LoadKnownGamesTests(unittest.TestCase):
    def test_loads_catalog_registry_and_slug_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo(root)
            known = load_known_games(root)
            self.assertTrue(known.contains(universe_id=994732206, slug="blox-fruits", name="Blox Fruits"))
            self.assertTrue(known.contains(slug="legacy-alias"))


if __name__ == "__main__":
    unittest.main()
