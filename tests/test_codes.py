import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from rbxlib.catalog import select_tracked_games  # noqa: E402
from rbxlib.codes import extract_codes, merge_codes  # noqa: E402
from rbxlib.feeds import codes_from_feed  # noqa: E402
from rbxlib.schema import validate_codes_document, validate_changelog  # noqa: E402


GAMES = [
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
        "curated": True,
    },
    {
        "universeId": 1,
        "placeId": 10,
        "slug": "fish-sim",
        "name": "Fish Sim",
        "curated": False,
    },
]


class ExtractCodesTests(unittest.TestCase):
    def test_labeled_line_keeps_code_and_stated_reward(self):
        found = extract_codes("Code: FREEPETS - a free pet")
        self.assertEqual(
            found,
            [{"code": "FREEPETS", "reward": "a free pet", "status": "active"}],
        )

    def test_comma_separated_codes_keep_only_stated_rewards(self):
        found = extract_codes("Codes: ALPHA - 10 coins, BETA")
        self.assertEqual(
            found,
            [
                {"code": "ALPHA", "reward": "10 coins", "status": "active"},
                {"code": "BETA", "reward": "", "status": "active"},
            ],
        )

    def test_use_code_sentence_captures_reward_after_for(self):
        found = extract_codes("Use code STARTER for 100 coins.")
        self.assertEqual(
            found,
            [{"code": "STARTER", "reward": "100 coins", "status": "active"}],
        )

    def test_expired_label_marks_expired_without_inventing_reward(self):
        found = extract_codes("Expired code: OLDBOOST - 50 gems")
        self.assertEqual(
            found,
            [{"code": "OLDBOOST", "reward": "50 gems", "status": "expired"}],
        )

    def test_code_block_reads_following_lines_until_blank_line(self):
        text = "\n".join(
            [
                "Welcome to the ocean.",
                "Active codes",
                "FREEPETS - free pet",
                "OLDGOLD - 50 gems (expired)",
                "",
                "Join the group for news.",
            ]
        )
        found = extract_codes(text)
        self.assertEqual(
            found,
            [
                {"code": "FREEPETS", "reward": "free pet", "status": "active"},
                {"code": "OLDGOLD", "reward": "50 gems", "status": "expired"},
            ],
        )

    def test_plain_description_without_a_published_code_yields_nothing(self):
        text = (
            "Welcome to Blox Fruits! Current level cap: 3000. "
            "The word code appears, but no code is published."
        )
        self.assertEqual(extract_codes(text), [])

    def test_rejects_stopwords_and_short_tokens(self):
        self.assertEqual(extract_codes("Code: the"), [])
        self.assertEqual(extract_codes("Code: AB"), [])
        self.assertEqual(extract_codes("Use code AND for fun."), [])

    def test_chat_command_style_code(self):
        found = extract_codes("Redeem with !code SUPERPET")
        self.assertEqual(
            found,
            [{"code": "SUPERPET", "reward": "", "status": "active"}],
        )

    def test_dedupes_repeated_code_and_prefers_expired(self):
        text = "Code: FREEPETS - a free pet\nExpired code: FREEPETS"
        found = extract_codes(text)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["code"], "FREEPETS")
        self.assertEqual(found[0]["status"], "expired")
        self.assertEqual(found[0]["reward"], "a free pet")


class MergeCodesTests(unittest.TestCase):
    def test_discovers_new_code_and_preserves_identity_fields(self):
        found = [
            {
                "gameSlug": "blox-fruits",
                "gameName": "Blox Fruits",
                "universeId": 994732206,
                "code": "EASTEREXP",
                "reward": "20 minutes of 2x EXP",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/2753915549",
            }
        ]
        codes, changelog = merge_codes(
            [],
            found,
            checked_universe_ids={994732206},
            checked_feed_urls=set(),
            now="2026-12-17T20:00:00Z",
        )
        self.assertEqual(codes[0]["firstSeenAt"], "2026-12-17T20:00:00Z")
        self.assertEqual(codes[0]["lastCheckedAt"], "2026-12-17T20:00:00Z")
        self.assertEqual(changelog["discovered"][0]["code"], "EASTEREXP")
        self.assertEqual(changelog["removed"], [])
        self.assertEqual(validate_codes_document({"generatedAt": "t", "codes": codes}), [])
        self.assertEqual(
            validate_changelog({"generatedAt": "t", **changelog}),
            [],
        )

    def test_removed_code_is_kept_as_expired_and_listed_once(self):
        existing = [
            {
                "gameSlug": "blox-fruits",
                "gameName": "Blox Fruits",
                "universeId": 994732206,
                "code": "OLDCODE",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/2753915549",
                "firstSeenAt": "2026-12-01T00:00:00Z",
                "lastCheckedAt": "2026-12-01T00:00:00Z",
            }
        ]
        codes, changelog = merge_codes(
            existing,
            [],
            checked_universe_ids={994732206},
            checked_feed_urls=set(),
            now="2026-12-17T20:00:00Z",
        )
        self.assertEqual(codes[0]["status"], "expired")
        self.assertEqual(codes[0]["firstSeenAt"], "2026-12-01T00:00:00Z")
        self.assertEqual(changelog["removed"][0]["code"], "OLDCODE")
        self.assertEqual(changelog["discovered"], [])

        again, changelog_again = merge_codes(
            codes,
            [],
            checked_universe_ids={994732206},
            checked_feed_urls=set(),
            now="2026-12-17T23:00:00Z",
        )
        self.assertEqual(again[0]["status"], "expired")
        self.assertEqual(changelog_again["removed"], [])

    def test_failed_check_does_not_expire_existing_codes(self):
        existing = [
            {
                "gameSlug": "fisch",
                "gameName": "Fisch",
                "universeId": 5750914919,
                "code": "FISHY",
                "reward": "bait",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/16732694052",
                "firstSeenAt": "2026-12-01T00:00:00Z",
                "lastCheckedAt": "2026-12-01T00:00:00Z",
            }
        ]
        codes, changelog = merge_codes(
            existing,
            [],
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-17T20:00:00Z",
        )
        self.assertEqual(codes, existing)
        self.assertEqual(changelog["discovered"], [])
        self.assertEqual(changelog["removed"], [])

    def test_same_code_is_not_duplicated_and_official_status_wins(self):
        existing = [
            {
                "gameSlug": "blox-fruits",
                "gameName": "Blox Fruits",
                "universeId": 994732206,
                "code": "EASTEREXP",
                "reward": "",
                "status": "unverified",
                "sourceUrl": "https://example.com/feed",
                "firstSeenAt": "2026-12-01T00:00:00Z",
                "lastCheckedAt": "2026-12-01T00:00:00Z",
            }
        ]
        found = [
            {
                "gameSlug": "blox-fruits",
                "gameName": "Blox Fruits",
                "universeId": 994732206,
                "code": "easterexp",
                "reward": "20 minutes of 2x EXP",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/2753915549",
                "official": True,
            }
        ]
        codes, changelog = merge_codes(
            existing,
            found,
            checked_universe_ids={994732206},
            checked_feed_urls={"https://example.com/feed"},
            now="2026-12-17T20:00:00Z",
        )
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["code"], "EASTEREXP")
        self.assertEqual(codes[0]["status"], "active")
        self.assertEqual(codes[0]["reward"], "20 minutes of 2x EXP")
        self.assertEqual(codes[0]["firstSeenAt"], "2026-12-01T00:00:00Z")
        self.assertEqual(codes[0]["sourceUrl"], "https://www.roblox.com/games/2753915549")
        self.assertEqual(changelog["discovered"], [])


class FeedTests(unittest.TestCase):
    def test_rss_item_matches_game_and_marks_feed_codes_unverified(self):
        xml = """<?xml version="1.0"?>
        <rss version="2.0"><channel>
          <item>
            <title>Blox Fruits codes for December</title>
            <link>https://example.com/blox-fruits-codes</link>
            <description>Code: EASTEREXP - 20 minutes of 2x EXP</description>
          </item>
          <item>
            <title>Unrelated site news</title>
            <link>https://example.com/news</link>
            <description>Code: NOTAGAMECODE - 5 gems</description>
          </item>
        </channel></rss>
        """
        found = codes_from_feed(xml, GAMES, feed_url="https://example.com/feed.xml")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["gameSlug"], "blox-fruits")
        self.assertEqual(found[0]["code"], "EASTEREXP")
        self.assertEqual(found[0]["reward"], "20 minutes of 2x EXP")
        self.assertEqual(found[0]["status"], "unverified")
        self.assertEqual(found[0]["sourceUrl"], "https://example.com/blox-fruits-codes")
        self.assertFalse(found[0]["official"])

    def test_feed_can_be_bound_to_one_catalog_game(self):
        xml = """<?xml version="1.0"?>
        <rss><channel><item>
          <title>New code drop</title>
          <link>https://example.com/fisch</link>
          <description>Use code BAITBOX for 10 bait.</description>
        </item></channel></rss>
        """
        found = codes_from_feed(
            xml,
            GAMES,
            feed_url="https://example.com/fisch.xml",
            game_slug="fisch",
        )
        self.assertEqual(found[0]["gameSlug"], "fisch")
        self.assertEqual(found[0]["code"], "BAITBOX")
        self.assertEqual(found[0]["reward"], "10 bait")

    def test_expired_feed_code_stays_expired(self):
        xml = """<rss><channel><item>
          <title>Fisch codes</title>
          <link>https://example.com/fisch</link>
          <description>Expired code: ROTTEN</description>
        </item></channel></rss>"""
        found = codes_from_feed(xml, GAMES, feed_url="https://example.com/fisch.xml")
        self.assertEqual(found[0]["status"], "expired")


class SelectGamesTests(unittest.TestCase):
    def test_curated_plus_following_catalog_entries(self):
        selected = select_tracked_games(GAMES, include_curated=True, extra_limit=1)
        self.assertEqual([g["slug"] for g in selected], ["blox-fruits", "fisch", "fish-sim"])

    def test_extra_limit_zero_is_curated_only(self):
        selected = select_tracked_games(GAMES, include_curated=True, extra_limit=0)
        self.assertEqual([g["slug"] for g in selected], ["blox-fruits", "fisch"])




class PunctuationAndSourceHardeningTests(unittest.TestCase):
    def test_merge_rejects_trailing_punctuation_duplicate_of_active_code(self):
        existing = [
            {
                "gameSlug": "anime-pixel-legends",
                "gameName": "Anime Pixel Legends",
                "universeId": 12345,
                "code": "50KCCU",
                "reward": "50 Gems",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/127888232241302",
                "firstSeenAt": "2026-12-18T00:00:00Z",
                "lastCheckedAt": "2026-12-18T00:00:00Z",
            }
        ]
        found = [
            {
                "gameSlug": "anime-pixel-legends",
                "gameName": "Anime Pixel Legends",
                "universeId": 12345,
                "code": "50KCCU!",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/anime-pixel-legends",
                "official": False,
            }
        ]
        codes, changelog = merge_codes(
            existing,
            found,
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-19T12:00:00Z",
        )
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["code"], "50KCCU")
        self.assertEqual(changelog["discovered"], [])

    def test_merge_rejects_trailing_punctuation_duplicate_of_expired_code(self):
        existing = [
            {
                "gameSlug": "anime-fighters",
                "gameName": "Anime Fighters",
                "universeId": 99999,
                "code": "SUMMEREVENT",
                "reward": "",
                "status": "expired",
                "sourceUrl": "https://www.roblox.com/games/1",
                "firstSeenAt": "2026-12-01T00:00:00Z",
                "lastCheckedAt": "2026-12-18T00:00:00Z",
            }
        ]
        found = [
            {
                "gameSlug": "anime-fighters",
                "gameName": "Anime Fighters",
                "universeId": 99999,
                "code": "SUMMEREVENT!!!",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/anime-fighters",
                "official": False,
            }
        ]
        codes, changelog = merge_codes(
            existing,
            found,
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-19T12:00:00Z",
        )
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["code"], "SUMMEREVENT")
        self.assertEqual(changelog["discovered"], [])

    def test_merge_skips_unconfirmed_single_source_nonofficial_code_without_reward(self):
        found = [
            {
                "gameSlug": "anime-pixel-legends",
                "gameName": "Anime Pixel Legends",
                "universeId": 12345,
                "code": "UNCONFIRMED1",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/anime-pixel-legends",
                "official": False,
            }
        ]
        codes, changelog = merge_codes(
            [],
            found,
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-19T12:00:00Z",
        )
        self.assertEqual(codes, [])
        self.assertEqual(changelog["discovered"], [])

    def test_merge_allows_two_source_nonofficial_code_without_reward(self):
        found = [
            {
                "gameSlug": "anime-pixel-legends",
                "gameName": "Anime Pixel Legends",
                "universeId": 12345,
                "code": "CONFIRMED2",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/anime-pixel-legends",
                "official": False,
            },
            {
                "gameSlug": "anime-pixel-legends",
                "gameName": "Anime Pixel Legends",
                "universeId": 12345,
                "code": "CONFIRMED2!",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://beebom.com/anime-pixel-legends-codes",
                "official": False,
            },
        ]
        codes, changelog = merge_codes(
            [],
            found,
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-19T12:00:00Z",
        )
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["code"], "CONFIRMED2")
        self.assertEqual(len(changelog["discovered"]), 1)


    def test_normalize_and_dedupe_multi_exclamation_and_case_variants(self):
        from rbxlib.codes import normalize_code_key

        self.assertEqual(normalize_code_key("10KCCU!"), "10kccu")
        self.assertEqual(normalize_code_key("10KCCU!!"), "10kccu")
        self.assertEqual(normalize_code_key("10KCCU!!!!"), "10kccu")
        self.assertEqual(normalize_code_key("10MVISITS!"), normalize_code_key("10MVisits!"))

        found = [
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10KCCU!!!!",
                "reward": "100 Coins",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/hunty-zombie",
                "official": False,
            },
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10KCCU!!",
                "reward": "100 Coins",
                "status": "active",
                "sourceUrl": "https://beebom.com/hunty-zombie-codes",
                "official": False,
            },
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10KCCU!",
                "reward": "100 Coins",
                "status": "active",
                "sourceUrl": "https://pockettactics.com/hunty-zombie/codes",
                "official": False,
            },
        ]
        codes, changelog = merge_codes(
            [],
            found,
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-19T12:00:00Z",
        )
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["code"], "10KCCU!")
        self.assertEqual(len(changelog["discovered"]), 1)

    def test_merge_collapses_existing_multi_punctuation_and_case_duplicates(self):
        existing = [
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10KCCU!!!!",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/hunty-zombie",
                "firstSeenAt": "2026-12-18T00:00:00Z",
                "lastCheckedAt": "2026-12-18T00:00:00Z",
            },
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10KCCU!",
                "reward": "100 Coins",
                "status": "active",
                "sourceUrl": "https://beebom.com/hunty-zombie-codes",
                "firstSeenAt": "2026-12-17T00:00:00Z",
                "lastCheckedAt": "2026-12-18T06:00:00Z",
            },
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10MVISITS!",
                "reward": "500 Gems",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/77777",
                "firstSeenAt": "2026-12-17T00:00:00Z",
                "lastCheckedAt": "2026-12-18T00:00:00Z",
            },
            {
                "gameSlug": "hunty-zombie",
                "gameName": "Hunty Zombie",
                "universeId": 77777,
                "code": "10MVisits!",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://robloxden.com/game-codes/hunty-zombie",
                "firstSeenAt": "2026-12-18T00:00:00Z",
                "lastCheckedAt": "2026-12-18T00:00:00Z",
            },
        ]
        codes, changelog = merge_codes(
            existing,
            [],
            checked_universe_ids=set(),
            checked_feed_urls=set(),
            now="2026-12-19T12:00:00Z",
        )
        self.assertEqual(len(codes), 2)
        by_code = {c["code"]: c for c in codes}
        self.assertIn("10KCCU!", by_code)
        self.assertEqual(by_code["10KCCU!"]["reward"], "100 Coins")
        self.assertEqual(by_code["10KCCU!"]["firstSeenAt"], "2026-12-17T00:00:00Z")
        self.assertIn("10MVISITS!", by_code)
        self.assertEqual(changelog["discovered"], [])
        self.assertEqual(changelog["removed"], [])

if __name__ == "__main__":
    unittest.main()


class TrendingAndCheckedGamesTests(unittest.TestCase):
    def test_select_trending_and_tracked_games_deduplicates_in_priority_order(self):
        from rbxlib.catalog import select_trending_and_tracked_games

        catalog = [
            {"universeId": 1, "placeId": 11, "slug": "steal-an-egg", "name": "Steal An Egg", "curated": True},
            {"universeId": 2, "placeId": 22, "slug": "rivals", "name": "RIVALS", "curated": True},
            {"universeId": 3, "placeId": 33, "slug": "murder-mystery-2", "name": "Murder Mystery 2", "curated": False},
            {"universeId": 4, "placeId": 44, "slug": "brookhaven-rp", "name": "Brookhaven RP", "curated": False},
            {"universeId": 5, "placeId": 55, "slug": "extra-game", "name": "Extra Game", "curated": False},
        ]
        monthly = [
            {"universeId": 1, "placeId": 11, "slug": "steal-an-egg", "name": "Steal An Egg"},
            {"universeId": 3, "placeId": 33, "slug": "murder-mystery-2", "name": "Murder Mystery 2"},
        ]
        primary_index = [
            {"universeId": 4, "slug": "brookhaven-rp", "playing": 400000},
            {"universeId": 1, "slug": "steal-an-egg", "playing": 500000},
        ]
        selected = select_trending_and_tracked_games(
            catalog,
            include_curated=True,
            extra_limit=1,
            monthly_top_games=monthly,
            primary_index_games=primary_index,
            top_playing_limit=2,
        )
        self.assertEqual(
            [g["slug"] for g in selected],
            ["steal-an-egg", "rivals", "murder-mystery-2", "brookhaven-rp", "extra-game"],
        )

    def test_build_checked_games_updates_only_live_checked_and_preserves_previous(self):
        import check_codes

        games = [
            {"universeId": 1, "slug": "steal-an-egg"},
            {"universeId": 2, "slug": "anime-pixel-legends"},
        ]
        existing = {
            "steal-an-egg": "2026-12-19T10:00:00Z",
            "anime-pixel-legends": "2026-12-19T10:00:00Z",
        }
        updated = check_codes.build_checked_games(
            existing,
            games,
            codes=[],
            checked_universe_ids={1},
            now="2026-12-19T19:30:00Z",
        )
        self.assertEqual(updated["steal-an-egg"], "2026-12-19T19:30:00Z")
        self.assertEqual(updated["anime-pixel-legends"], "2026-12-19T10:00:00Z")

    def test_validate_codes_document_accepts_and_validates_checked_games(self):
        doc_ok = {
            "generatedAt": "2026-12-19T19:30:00Z",
            "checkedGames": {"steal-an-egg": "2026-12-19T19:30:00Z"},
            "codes": [],
        }
        self.assertEqual(validate_codes_document(doc_ok), [])
        doc_bad = {
            "generatedAt": "2026-12-19T19:30:00Z",
            "checkedGames": ["not-a-dict"],
            "codes": [],
        }
        self.assertTrue(validate_codes_document(doc_bad))
