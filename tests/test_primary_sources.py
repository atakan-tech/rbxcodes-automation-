"""Unit tests for the primary-sources Roblox code discovery pipeline."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from rbxlib.primary_sources import (
    extract_codes_from_trello_board,
    extract_primary_candidates_from_text,
    extract_social_links,
    is_high_confidence_code,
)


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


if __name__ == "__main__":
    unittest.main()
