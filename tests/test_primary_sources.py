"""Unit tests for the primary-sources Roblox code discovery pipeline."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_codes
from rbxlib.codes import merge_codes
from rbxlib.primary_sources import (
    candidate_to_code_found,
    extract_codes_from_trello_board,
    extract_primary_candidates_from_text,
    extract_social_links,
    is_high_confidence_code,
    is_high_confidence_primary_candidate,
    split_primary_candidates,
)
from rbxlib.schema import validate_changelog, validate_codes_document


def _make_cand(
    code: str,
    snippet: str,
    *,
    source_type: str = "roblox_description",
    status: str = "active",
    slug: str = "test-game",
    universe_id: int = 1001,
    reward: str = "",
) -> dict:
    return {
        "game": "Test Game",
        "slug": slug,
        "universeId": universe_id,
        "code": code,
        "status": status,
        "reward": reward,
        "sourceType": source_type,
        "sourceUrl": f"https://www.roblox.com/games/{universe_id}",
        "snippet": snippet,
        "detectedAt": "2026-12-19T00:00:00Z",
        "playing": 500,
        "gameUpdated": "2026-12-19T00:00:00Z",
    }


class PrimarySourcesTests(unittest.TestCase):
    def test_extracts_social_links_and_filters_roblox_defaults(self):
        text = (
            "Play https://www.roblox.com/games/12345 and https://www.roblox.com/groups/999!\n"
            "Follow us on Twitter: @MyDevStudio and https://x.com/roblox!\n"
            "Official YouTube: https://www.youtube.com/@MyDevStudioYT\n"
            "Join Discord: https://discord.gg/mydev123\n"
            "Wiki Trello: https://trello.com/b/AbC123Xy/game-wiki\n"
        )
        links = extract_social_links(text)
        self.assertEqual(links["xHandles"], ["@MyDevStudio"])
        self.assertEqual(links["youtubeChannels"], ["https://www.youtube.com/@MyDevStudioYT"])
        self.assertEqual(links["discordInvites"], ["https://discord.gg/mydev123"])
        self.assertEqual(links["trelloBoards"], ["https://trello.com/b/AbC123Xy"])

    def test_high_confidence_code_filter_rejects_common_words(self):
        self.assertFalse(is_high_confidence_code("UPDATE"))
        self.assertFalse(is_high_confidence_code("Discord"))
        self.assertFalse(is_high_confidence_code("Free"))
        self.assertFalse(is_high_confidence_code("123"))
        self.assertTrue(is_high_confidence_code("UPDATE25"))
        self.assertTrue(is_high_confidence_code("FREE_GEMS"))
        self.assertTrue(is_high_confidence_code("SUB2GAMER"))

    def test_extracts_quoted_and_labeled_codes_from_shout(self):
        shout = 'New milestone! Use code "LIKES50K" for 500 Gems! Codes: WINTER2026 - 2x Boost'
        cands = extract_primary_candidates_from_text(shout)
        codes = {c["code"] for c in cands}
        self.assertIn("LIKES50K", codes)
        self.assertIn("WINTER2026", codes)

    def test_extracts_active_and_expired_codes_from_trello_json(self):
        board = {
            "name": "Test Game Trello",
            "shortUrl": "https://trello.com/b/AbC123Xy",
            "lists": [
                {"id": "l1", "name": "Active Codes", "closed": False},
                {"id": "l2", "name": "Expired Codes", "closed": False},
                {"id": "l3", "name": "Bosses", "closed": False},
            ],
            "cards": [
                {
                    "id": "c1",
                    "idList": "l1",
                    "name": "BOSSRAID99 - 1000 Coins",
                    "desc": "",
                    "closed": False,
                    "shortUrl": "https://trello.com/c/aaa111",
                },
                {
                    "id": "c2",
                    "idList": "l2",
                    "name": "OLDRELEASE1",
                    "desc": "",
                    "closed": False,
                    "shortUrl": "https://trello.com/c/bbb222",
                },
                {
                    "id": "c3",
                    "idList": "l3",
                    "name": "Shadow Dragon",
                    "desc": "Drops rare sword",
                    "closed": False,
                    "shortUrl": "https://trello.com/c/ccc333",
                },
            ],
        }
        cands = extract_codes_from_trello_board(board)
        by_code = {c["code"]: c for c in cands}
        self.assertIn("BOSSRAID99", by_code)
        self.assertEqual(by_code["BOSSRAID99"]["status"], "active")
        self.assertEqual(by_code["BOSSRAID99"]["reward"], "1000 Coins")
        self.assertIn("OLDRELEASE1", by_code)
        self.assertEqual(by_code["OLDRELEASE1"]["status"], "expired")
        self.assertNotIn("Shadow", by_code)

    def test_high_confidence_primary_candidate_accepts_explicit_official_phrases(self):
        good_cases = [
            _make_cand("UPDATE3", "Like the game! CODE: UPDATE3 for $30,000 free cash."),
            _make_cand("BIKER", '🎁 Use code "BIKER" in-game for 500 coins!'),
            _make_cand("SNOWDAY", "⭐ Use code: SNOWDAY to claim 3 FREE Instant Hatches!"),
            _make_cand("GYMXMAS", "🎁 Christmas Bonus code: GYMXMAS [Claim today]"),
            _make_cand("100LIKES", "🎁 Codes: 100LIKES, CHAOS, XMAS."),
            _make_cand("CHAOS", "🎁 Codes: 100LIKES, CHAOS, XMAS."),
            _make_cand("REDEEM99", "Redeem code REDEEM99 for double XP!", source_type="roblox_group_shout"),
            _make_cand("BOOST50", "New code - BOOST50 for 2x luck!", source_type="roblox_group_shout"),
        ]
        for cand in good_cases:
            with self.subTest(code=cand["code"]):
                self.assertTrue(is_high_confidence_primary_candidate(cand))

        found_desc = candidate_to_code_found(good_cases[0])
        self.assertEqual(found_desc["source"], "roblox-description")
        self.assertEqual(found_desc["status"], "active")

        found_shout = candidate_to_code_found(good_cases[-1])
        self.assertEqual(found_shout["source"], "roblox-group-shout")
        self.assertEqual(found_shout["status"], "active")

    def test_high_confidence_primary_candidate_rejects_noise_stopwords_and_non_promo(self):
        bad_cases = [
            # Bare uppercase word without explicit code context
            _make_cand("CANOPY", "Turn a tiny wooden deck high in the jungle canopy into a treetop!"),
            _make_cand("WORM", "Unlock worms with huge multipliers!"),
            # Stopwords even next to "code:"
            _make_cand("UPDATE", "Use code UPDATE for free rewards"),
            _make_cand("FREE", "Code: FREE"),
            _make_cand("DISCORD", "Code: DISCORD"),
            _make_cand("SOON", "New code: SOON"),
            # Pure numbers / years / dates
            _make_cand("2026", "Code: 2026"),
            _make_cand("500", "Code: 500"),
            _make_cand("5072", "[Floor Code: 5072]"),
            # Milestone announcements
            _make_cand("50K", "Next code at 50K likes!"),
            _make_cand("120K", "Next Code: 120K likes!"),
            # Previous / expired context
            _make_cand("OLD100", "Previous Codes: OLD100"),
            _make_cand("OLD200", "Use code OLD200 (expired)"),
            _make_cand("EXPIRED1", "Code: EXPIRED1", status="expired"),
            # Truncated version or backslash token
            _make_cand("DRAGV1", "NEW CODE : DRAGV1.2.0"),
            # Non-primary source (Trello stays in review)
            _make_cand("BOSSRAID99", "Code: BOSSRAID99", source_type="trello_json"),
            # Too short / too long / URL
            _make_cand("AB", "Code: AB"),
            _make_cand("A" * 25, f"Code: {'A' * 25}"),
            _make_cand("discord.gg/abc", "Code: discord.gg/abc"),
        ]
        for cand in bad_cases:
            with self.subTest(code=cand["code"], snippet=cand["snippet"]):
                self.assertFalse(is_high_confidence_primary_candidate(cand))

    def test_split_primary_candidates_dedupes_case_insensitively_and_routes_review(self):
        existing = [
            {
                "gameSlug": "test-game",
                "gameName": "Test Game",
                "universeId": 1001,
                "code": "ExistingCode",
                "reward": "",
                "status": "active",
                "sourceUrl": "https://www.roblox.com/games/1001",
                "firstSeenAt": "2026-12-18T00:00:00Z",
                "lastCheckedAt": "2026-12-18T00:00:00Z",
            }
        ]
        cands = [
            _make_cand("EXISTINGCODE", 'Use code "EXISTINGCODE" for gems!'),
            _make_cand("NEWCODE50", 'Use code "NEWCODE50" for 50 gems!', reward="50 gems"),
            _make_cand("newcode50", 'Code: newcode50'),
            _make_cand("AMBIGUOUS", "Welcome to AMBIGUOUS world!"),
        ]
        promoted, review = split_primary_candidates(cands, existing)
        self.assertEqual([item["code"] for item in promoted], ["NEWCODE50"])
        self.assertEqual(promoted[0]["source"], "roblox-description")
        self.assertEqual([item["code"] for item in review], ["AMBIGUOUS"])

    def test_end_to_end_check_codes_merges_and_validates_auto_promoted_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "data").mkdir()

            catalog = {
                "games": [
                    {
                        "universeId": 1001,
                        "placeId": 2001,
                        "slug": "curated-game",
                        "name": "Curated Game",
                        "curated": True,
                    }
                ]
            }
            (root / "config" / "games-catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
            (root / "config" / "codes-sources.json").write_text(
                json.dumps({"includeCurated": True, "extraGames": 0, "feeds": []}),
                encoding="utf-8",
            )
            (root / "data" / "codes.json").write_text(
                json.dumps({"generatedAt": "2026-12-18T00:00:00Z", "codes": []}),
                encoding="utf-8",
            )

            fake_ps_stats = {
                "gamesFetchedLive": 1,
                "totalCatalogGames": 1,
                "batchRequests": 1,
                "groupsCheckedThisRun": 1,
                "discoveredXHandles": 0,
                "discoveredYouTubeChannels": 0,
                "discoveredTrelloBoards": 0,
                "newCandidatesSpotted": 2,
                "autoPromotedCount": 1,
                "reviewCandidatesCount": 1,
                "elapsedSeconds": 0.1,
                "autoPromotedFound": [
                    candidate_to_code_found(
                        _make_cand(
                            "AUTO500",
                            'Use code "AUTO500" for 500 Cash!',
                            slug="another-game",
                            universe_id=9009,
                            reward="500 Cash",
                        )
                    )
                ],
            }

            with (
                patch.object(check_codes, "collect_game_rows", return_value={1001: {"id": 1001, "rootPlaceId": 2001, "description": ""}}),
                patch.object(check_codes, "run_primary_sources_scan", return_value=fake_ps_stats),
            ):
                rc = check_codes.run(root, smoke=False)

            self.assertEqual(rc, 0)
            codes_doc = json.loads((root / "data" / "codes.json").read_text(encoding="utf-8"))
            changelog_doc = json.loads((root / "data" / "codes-changelog.json").read_text(encoding="utf-8"))

            self.assertEqual(validate_codes_document(codes_doc), [])
            self.assertEqual(validate_changelog(changelog_doc), [])
            self.assertEqual(len(codes_doc["codes"]), 1)
            rec = codes_doc["codes"][0]
            self.assertEqual(rec["code"], "AUTO500")
            self.assertEqual(rec["status"], "active")
            self.assertEqual(rec["source"], "roblox-description")
            self.assertEqual(len(changelog_doc["discovered"]), 1)


if __name__ == "__main__":
    unittest.main()
