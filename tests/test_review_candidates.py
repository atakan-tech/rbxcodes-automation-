import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import review_candidates as rc


NOW_STR = "2026-12-21T18:00:00Z"
NOW_DT = datetime(2026, 12, 21, 18, 0, 0, tzinfo=timezone.utc)


def _cand(
    code: str = "CHRISTMAS26",
    slug: str = "golf-frenzy",
    uid: int = 1001,
    source_type: str = "roblox_description",
    source_url: str = "https://www.roblox.com/games/1001",
    detected_at: str = "2026-12-21T15:00:00Z",
    **extra,
) -> dict:
    item = {
        "game": "Test Game",
        "slug": slug,
        "universeId": uid,
        "code": code,
        "status": "active",
        "reward": "",
        "sourceType": source_type,
        "sourceUrl": source_url,
        "snippet": "",
        "detectedAt": detected_at,
        "playing": 500,
    }
    item.update(extra)
    return item


class CandidateReviewClassificationTests(unittest.TestCase):
    def _classify(self, cand, live_text, *, existing_uid=None, existing_slug=None, expired_slug=None, max_age=14):
        return rc.classify_candidate(
            cand,
            live_text,
            existing_by_uid=existing_uid or set(),
            existing_by_slug=existing_slug or set(),
            expired_by_slug=expired_slug or set(),
            now_dt=NOW_DT,
            max_age_days=max_age,
        )

    def test_promotes_direct_code_announcement_and_seasonal_word(self):
        dec = self._classify(_cand(code="Christmas"), 'Use code "Christmas" for FREE CANES!')
        self.assertEqual(dec.action, "promote")
        self.assertEqual(dec.reason, "verified_live_code_context")

        dec2 = self._classify(_cand(code="CHRISTMAS"), "CHRISTMAS EVENT! Use code CHRISTMAS!")
        self.assertEqual(dec2.action, "promote")

    def test_promotes_multiline_active_code_list(self):
        desc = "Welcome to Tree Mansion!\n\nGet a head start! Redeem these codes:\nCANOPY, MANSION\n"
        dec = self._classify(_cand(code="CANOPY"), desc)
        self.assertEqual(dec.action, "promote")

    def test_promotes_group_shout_code(self):
        cand = _cand(
            code="SHOUT2026",
            source_type="roblox_group_shout",
            source_url="https://www.roblox.com/groups/123456",
        )
        dec = self._classify(cand, "New update out! Redeem code SHOUT2026 for 500 gems!")
        self.assertEqual(dec.action, "promote")

    def test_rejects_seasonal_word_without_code_context(self):
        desc = "CHRISTMAS UPDATE P2! Added new snowy map and hats. Play with friends!"
        dec = self._classify(_cand(code="CHRISTMAS"), desc)
        self.assertEqual(dec.action, "reject")
        self.assertEqual(dec.reason, "no_code_context_in_source")

    def test_rejects_numeric_floor_code_and_non_promo_code(self):
        dec_num = self._classify(_cand(code="5072"), "[Floor Code: 5072]")
        self.assertEqual(dec_num.action, "reject")
        self.assertEqual(dec_num.reason, "numeric_or_date_token")

        dec_door = self._classify(_cand(code="VAULT99"), "Secret Door code: VAULT99 to open the gate.")
        self.assertEqual(dec_door.action, "reject")
        self.assertEqual(dec_door.reason, "non_promo_code_context")

    def test_rejects_milestone_not_active_code(self):
        dec = self._classify(_cand(code="120K"), "Code: RELEASE. Next Code: 120K likes!")
        self.assertEqual(dec.action, "reject")
        self.assertEqual(dec.reason, "milestone_not_active_code")

    def test_rejects_truncated_tokens(self):
        dec_ver = self._classify(_cand(code="DRAGDRIVESIMULATORV1"), "NEW CODE : DRAGDRIVESIMULATORV1.2.0")
        self.assertEqual(dec_ver.action, "reject")
        self.assertEqual(dec_ver.reason, "truncated_token")

        dec_hyph = self._classify(_cand(code="UPDATE5"), "CODES: UPDATE5!, UPDATE5-15MIN")
        self.assertEqual(dec_hyph.action, "reject")
        self.assertEqual(dec_hyph.reason, "truncated_token")

    def test_rejects_expired_date_and_expired_marker(self):
        dec_date = self._classify(
            _cand(code="Thanksgiving2026"),
            'Limited-Time Code "Thanksgiving2026" - Valid until December 2.',
        )
        self.assertEqual(dec_date.action, "reject")
        self.assertEqual(dec_date.reason, "expired_date_in_source")

        dec_exp = self._classify(_cand(code="OLDGIFT"), "CODES: OLDGIFT (expired)")
        self.assertEqual(dec_exp.action, "reject")
        self.assertEqual(dec_exp.reason, "expired_in_source")

    def test_rejects_duplicates_and_known_expired(self):
        dec_dup = self._classify(
            _cand(code="WINTER26", uid=1001),
            "Use code WINTER26!",
            existing_uid={(1001, "winter26")},
        )
        self.assertEqual(dec_dup.action, "reject")
        self.assertEqual(dec_dup.reason, "already_in_codes_json")

        dec_exp = self._classify(
            _cand(code="OLD2024", slug="adopt-me"),
            "Use code OLD2024!",
            expired_slug={("adopt-me", "old2024")},
        )
        self.assertEqual(dec_exp.action, "reject")
        self.assertEqual(dec_exp.reason, "already_in_expired_codes")

    def test_rejects_missing_from_live_source_and_stopwords(self):
        dec_missing = self._classify(_cand(code="GONE999"), "Codes: STILLHERE")
        self.assertEqual(dec_missing.action, "reject")
        self.assertEqual(dec_missing.reason, "not_present_in_live_source")

        dec_stop = self._classify(_cand(code="DISCORD"), "Codes: DISCORD")
        self.assertEqual(dec_stop.action, "reject")
        self.assertEqual(dec_stop.reason, "url_or_handle_token")

    def test_keeps_borderline_previous_codes_short_word_and_fetch_failure(self):
        dec_prev = self._classify(_cand(code="2K-LIKES"), "Previous Codes: 2K-LIKES, THXFOR5K")
        self.assertEqual(dec_prev.action, "keep")
        self.assertEqual(dec_prev.reason, "previous_codes_section")

        dec_short = self._classify(_cand(code="NEW"), "Code: NEW, 100likes")
        self.assertEqual(dec_short.action, "keep")
        self.assertEqual(dec_short.reason, "short_generic_word")

        dec_fail = self._classify(_cand(code="MERRYGOLF"), None)
        self.assertEqual(dec_fail.action, "keep")
        self.assertEqual(dec_fail.reason, "source_fetch_failed")

    def test_expires_old_unconfirmed_candidate(self):
        old_cand = _cand(code="OLDSTALE", detected_at="2026-12-01T10:00:00Z")
        dec = self._classify(old_cand, "Use code OLDSTALE!")
        self.assertEqual(dec.action, "expire")
        self.assertEqual(dec.reason, "expired_unconfirmed_14d")


class CandidateReviewEndToEndTests(unittest.TestCase):
    def _setup_temp_repo(self, tmp: Path):
        (tmp / "data").mkdir(parents=True)
        (tmp / "reports").mkdir(parents=True)
        (tmp / "data" / "codes.json").write_text(
            json.dumps({"generatedAt": NOW_STR, "checkedGames": {}, "codes": []}),
            encoding="utf-8",
        )
        (tmp / "data" / "expired-codes.json").write_text(
            json.dumps({"updatedAt": NOW_STR, "games": {"golf-frenzy": [{"code": "EXPIRED1"}]}}),
            encoding="utf-8",
        )
        candidates = [
            _cand(code="MERRYGOLF", slug="golf-frenzy", uid=1001),
            _cand(code="EXPIRED1", slug="golf-frenzy", uid=1001),
            _cand(code="2K-LIKES", slug="evomon", uid=2002),
            _cand(code="STALECODE", slug="old-game", uid=3003, detected_at="2026-11-30T00:00:00Z"),
        ]
        (tmp / "data" / "primary-source-candidates.json").write_text(
            json.dumps({"generatedAt": NOW_STR, "count": len(candidates), "autoPromotedCount": 0, "candidates": candidates}),
            encoding="utf-8",
        )

    def test_dry_run_does_not_write_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._setup_temp_repo(root)
            res = rc.run_review(
                root,
                dry_run=True,
                now=NOW_STR,
                live_descriptions={
                    1001: 'Code "MERRYGOLF" for a free gift! Code "EXPIRED1"',
                    2002: "Previous Codes: 2K-LIKES",
                    3003: "Use code STALECODE",
                },
                live_shouts={},
            )
            self.assertEqual(res["promotedCount"], 1)
            self.assertEqual(res["rejectedCount"], 1)
            self.assertEqual(res["keptCount"], 1)
            self.assertEqual(res["expiredCount"], 1)
            self.assertFalse((root / "reports" / "candidate-review-log.md").exists())
            codes_after = json.loads((root / "data" / "codes.json").read_text(encoding="utf-8"))
            self.assertEqual(len(codes_after["codes"]), 0)

    def test_live_run_promotes_and_writes_state_and_log(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._setup_temp_repo(root)
            res = rc.run_review(
                root,
                dry_run=False,
                now=NOW_STR,
                live_descriptions={
                    1001: 'Code "MERRYGOLF" for a free gift! Code "EXPIRED1"',
                    2002: "Previous Codes: 2K-LIKES",
                    3003: "Use code STALECODE",
                },
                live_shouts={},
            )
            self.assertEqual(res["promotedCount"], 1)
            self.assertTrue(res["wroteCodes"])
            codes_after = json.loads((root / "data" / "codes.json").read_text(encoding="utf-8"))
            self.assertEqual(len(codes_after["codes"]), 1)
            self.assertEqual(codes_after["codes"][0]["code"], "MERRYGOLF")
            self.assertEqual(codes_after["codes"][0]["status"], "active")
            self.assertEqual(codes_after["codes"][0]["source"], "roblox-description")

            cands_after = json.loads((root / "data" / "primary-source-candidates.json").read_text(encoding="utf-8"))
            self.assertEqual(len(cands_after["candidates"]), 1)
            self.assertEqual(cands_after["candidates"][0]["code"], "2K-LIKES")
            self.assertEqual(cands_after["candidates"][0]["reviewReason"], "previous_codes_section")

            state_after = json.loads((root / "data" / "candidate-review-state.json").read_text(encoding="utf-8"))
            self.assertIn("1001:expired1", state_after["rejected"])
            self.assertIn("3003:stalecode", state_after["rejected"])

            log_md = (root / "reports" / "candidate-review-log.md").read_text(encoding="utf-8")
            self.assertIn("MERRYGOLF", log_md)
            self.assertIn("Promoted:** 1", log_md)



    def test_recheck_cooldown_skips_recently_reviewed_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._setup_temp_repo(root)
            # First run promotes MERRYGOLF, rejects EXPIRED1, expires STALECODE, keeps 2K-LIKES
            rc.run_review(
                root,
                dry_run=False,
                now=NOW_STR,
                live_descriptions={
                    1001: 'Code "MERRYGOLF" for a free gift! Code "EXPIRED1"',
                    2002: "Previous Codes: 2K-LIKES",
                    3003: "Use code STALECODE",
                },
                live_shouts={},
            )
            log_before = (root / "reports" / "candidate-review-log.md").read_text(encoding="utf-8")

            # Second run 15 minutes later: 2K-LIKES is within 60-min cooldown -> 0 fetches, 0 writes
            res2 = rc.run_review(
                root,
                dry_run=False,
                now="2026-12-21T18:15:00Z",
                recheck_minutes=60,
                no_fetch=False,
            )
            self.assertEqual(res2["skippedCooldownCount"], 1)
            self.assertEqual(res2["keptCount"], 1)
            self.assertFalse(res2["wroteCodes"])
            self.assertFalse(res2["wroteCandidates"])
            self.assertFalse(res2["wroteState"])
            log_after = (root / "reports" / "candidate-review-log.md").read_text(encoding="utf-8")
            self.assertEqual(log_before, log_after)


if __name__ == "__main__":
    unittest.main()
