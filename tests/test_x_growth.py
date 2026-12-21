"""Unit tests for X growth features (10 templates, threads, instant, expired, reply list)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "social"))

import buffer_client
import captions
import run_x_expired
import run_x_instant
import run_x_pinterest
import run_x_reply_list


class FakeBufferClient:
    def __init__(self, free_slots: int = 10):
        self.free = free_slots
        self.created: list[dict] = []
        self.uploaded: list[str] = []

    def free_slots(self, organization_id: str, channel_id: str, limit: int = 10) -> int:
        return self.free

    def upload_file(self, path, organization_id: str) -> dict:
        self.uploaded.append(str(path))
        return {"id": f"asset_{len(self.uploaded)}"}

    def create_post(self, *, channel_id: str, text: str, assets=None, metadata=None, mode: str = "addToQueue") -> dict:
        rec = {
            "id": f"post_{len(self.created) + 1}",
            "channel_id": channel_id,
            "text": text,
            "assets": assets or [],
            "metadata": metadata or {},
            "mode": mode,
        }
        self.created.append(rec)
        return {"id": rec["id"], "status": "sent"}


def _sample_game(slug="blox-fruits", name="Blox Fruits", codes=None):
    return {
        "slug": slug,
        "name": name,
        "codes": codes
        or [
            {"code": "SUB2GAMERROBOT_EXP1", "reward": "2x EXP (20 mins)", "addedAt": "2026-12-21T16:00:00Z"},
            {"code": "KITT_RESET", "reward": "Stat Reset", "addedAt": "2026-12-20T10:00:00Z"},
            {"code": "BIGN", "reward": "", "addedAt": "2026-12-19T10:00:00Z"},
        ],
        "activeCount": 3,
        "url": f"https://rbxcodes.online/codes/{slug}",
    }


class TestXTemplatesAndThreads(unittest.TestCase):
    def test_ten_templates_exist_and_have_no_links(self):
        self.assertEqual(len(captions.X_POST_TEMPLATES), 10)
        game = _sample_game()
        for prev in range(10):
            text, idx, code = captions.x_caption_with_meta(game, last_template_index=prev)
            self.assertNotEqual(idx, prev, "Must never repeat the previous template")
            self.assertLessEqual(len(text), 280)
            self.assertIn(code, text)
            self.assertIn("Blox Fruits", text)
            self.assertNotIn("http://", text)
            self.assertNotIn("https://", text)
            self.assertNotIn("rbxcodes.online", text)

    def test_hashtag_has_no_spaces(self):
        self.assertEqual(captions.game_tag({"name": "Blox Fruits", "slug": "blox-fruits"}), "#BloxFruits")
        self.assertEqual(captions.game_tag({"name": "Grow a Garden!", "slug": "grow-a-garden"}), "#GrowAGarden")

    def test_unknown_reward_uses_safe_fallback(self):
        game = _sample_game(codes=[{"code": "MYSTERY1", "reward": ""}, {"code": "M2", "reward": ""}, {"code": "M3", "reward": ""}])
        text = captions.x_caption(game)
        self.assertIn(captions.FALLBACK_REWARD, text)
        self.assertNotIn("Free free", text)

    def test_reply_caption_contains_game_url(self):
        game = _sample_game()
        reply = captions.x_reply_caption(game)
        self.assertIn("https://rbxcodes.online/codes/blox-fruits", reply)
        self.assertIn("Blox Fruits", reply)
        self.assertLessEqual(len(reply), 280)

    def test_buffer_thread_metadata_shape(self):
        assets = [buffer_client.image_asset("asset_1")]
        meta = buffer_client.metadata_for("x", root_text="Root", reply_text="Reply https://rbxcodes.online/codes/rivals", assets=assets)
        thread = meta["twitter"]["thread"]
        self.assertEqual(len(thread), 2)
        self.assertEqual(thread[0]["text"], "Root")
        self.assertEqual(thread[0]["assets"], assets)
        self.assertEqual(thread[1]["text"], "Reply https://rbxcodes.online/codes/rivals")
        self.assertEqual(thread[1]["assets"], [])


class TestXInstantAndExpired(unittest.TestCase):
    def test_instant_post_dedup_and_hourly_cap(self):
        now = datetime(2026, 12, 21, 17, 30, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data" / "social-state").mkdir(parents=True)
            changelog = {
                "generatedAt": now.isoformat(),
                "discovered": [
                    {
                        "gameSlug": "rivals",
                        "gameName": "RIVALS",
                        "code": "NEWCODE1",
                        "reward": "5 Keys",
                        "status": "active",
                        "firstSeenAt": (now - timedelta(minutes=10)).isoformat(),
                    },
                    {
                        "gameSlug": "fisch",
                        "gameName": "Fisch",
                        "code": "FISCHNEW",
                        "reward": "",
                        "status": "active",
                        "firstSeenAt": (now - timedelta(minutes=15)).isoformat(),
                    },
                    {
                        "gameSlug": "blox-fruits",
                        "gameName": "Blox Fruits",
                        "code": "THIRDGAME",
                        "reward": "2x EXP",
                        "status": "active",
                        "firstSeenAt": (now - timedelta(minutes=20)).isoformat(),
                    },
                ],
            }
            (root / "data" / "codes-changelog.json").write_text(json.dumps(changelog), encoding="utf-8")
            (root / "data" / "codes.json").write_text(json.dumps({"codes": []}), encoding="utf-8")

            client = FakeBufferClient()
            args = SimpleNamespace(root=str(root), dry_run=False, offline=True, skip_render=True, include_live=False, max_age_hours=2.0)
            res1 = run_x_instant.run(args, client=client, now=now)
            # Hourly cap is 2 -> only 2 posted
            self.assertEqual(len(res1["posted"]), 2)
            self.assertEqual(len(client.created), 2)
            # Each post is threaded with root (no link) + reply (own game link)
            for post in client.created:
                thread = post["metadata"]["twitter"]["thread"]
                self.assertEqual(len(thread), 2)
                self.assertNotIn("rbxcodes.online", thread[0]["text"])
                self.assertIn("rbxcodes.online/codes/", thread[1]["text"])

            # Running again within the same hour hits hourly cap -> 0 posted
            res2 = run_x_instant.run(args, client=client, now=now + timedelta(minutes=5))
            self.assertEqual(len(res2["posted"]), 0)
            self.assertTrue(res2["skipped"])

    def test_expired_daily_post_single_game_binding(self):
        now = datetime(2026, 12, 21, 18, 30, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data" / "social-state").mkdir(parents=True)
            (root / "data" / "codes.json").write_text(json.dumps({"codes": []}), encoding="utf-8")
            (root / "data" / "expired-codes.json").write_text(
                json.dumps(
                    {
                        "games": {
                            "adopt-me": [
                                {"code": "OLD1", "status": "expired"},
                                {"code": "OLD2", "status": "expired"},
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            client = FakeBufferClient()
            args = SimpleNamespace(root=str(root), dry_run=False, offline=True, skip_render=True, force=False)
            res = run_x_expired.run(args, client=client, now=now)
            self.assertEqual(len(res["posted"]), 1)
            self.assertEqual(res["posted"][0]["slug"], "adopt-me")
            thread = client.created[0]["metadata"]["twitter"]["thread"]
            self.assertIn("OLD1", thread[0]["text"])
            self.assertIn("OLD2", thread[0]["text"])
            self.assertNotIn("rbxcodes.online", thread[0]["text"])
            self.assertIn("https://rbxcodes.online/codes/adopt-me", thread[1]["text"])


class TestXReplyList(unittest.TestCase):
    def test_code_ask_gets_real_working_code_without_link(self):
        games = [_sample_game("rivals", "RIVALS", [{"code": "COMMUNITY29", "reward": "1 Wrap"}])]
        tweet = {
            "id": "1234567890",
            "author": "robloxplayer1",
            "text": "Anyone have working RIVALS codes right now?",
            "url": "https://x.com/robloxplayer1/status/1234567890",
            "source": "x_search_code_ask",
        }
        reply, reason = run_x_reply_list.suggest_reply(tweet, games, index=0)
        self.assertIn("COMMUNITY29", reply)
        self.assertIn("RIVALS", reply)
        self.assertNotIn("http", reply)
        self.assertNotIn("rbxcodes.online", reply)
        self.assertIn("Direkter Code", reason)

        intent = run_x_reply_list.build_intent_url(tweet["id"], reply)
        self.assertTrue(intent.startswith("https://x.com/intent/post?"))
        self.assertIn("in_reply_to=1234567890", intent)
        self.assertIn("text=", intent)

    def test_update_tweet_uses_selina_template_and_html_renders(self):
        games = [_sample_game()]
        tweet = {
            "id": "999888777",
            "author": "Roblox",
            "text": "Check out the new trailer for the winter event!",
            "url": "https://x.com/Roblox/status/999888777",
            "source": "syndication",
        }
        reply, reason = run_x_reply_list.suggest_reply(tweet, games, index=0)
        self.assertEqual(reply, run_x_reply_list.REPLY_TEMPLATES[6])
        self.assertIn("Trailer", reason)

        subject, html_body = run_x_reply_list.render_html_email(
            [
                {
                    "id": tweet["id"],
                    "author": tweet["author"],
                    "text": tweet["text"],
                    "url": tweet["url"],
                    "reply": reply,
                    "reason": reason,
                    "intentUrl": run_x_reply_list.build_intent_url(tweet["id"], reply),
                }
            ],
            [],
        )
        self.assertIn("Antwort-Liste", subject)
        self.assertIn("https://x.com/intent/post?in_reply_to=999888777", html_body)
        self.assertIn("Auf X antworten", html_body)


    def test_empty_x_results_builds_copy_ready_code_fallback_and_live_searches(self):
        games = [
            _sample_game("rivals", "RIVALS", [
                {"code": "NEW_RIVALS", "reward": "1 Wrap", "addedAt": "2026-12-21T18:00:00Z", "status": "active"},
                {"code": "OLD_RIVALS", "reward": "Old", "addedAt": "2026-12-18T10:00:00Z", "status": "active"},
                {"code": "EXPIRED", "reward": "", "addedAt": "2026-12-21T19:00:00Z", "status": "expired"},
            ]),
            _sample_game("fisch", "Fisch", [{"code": "FISCH_NEW", "reward": "Bait", "addedAt": "2026-12-21T17:00:00Z", "status": "active"}]),
            _sample_game("blox-fruits", "Blox Fruits", [{"code": "BLOX_NEW", "reward": "2x EXP", "addedAt": "2026-12-21T16:00:00Z", "status": "active"}]),
        ]
        suggestions, searches = run_x_reply_list.build_fallback_suggestions(games, limit=8, rotation=0)
        self.assertEqual(len(suggestions), 8)
        self.assertEqual(len(searches), 5)
        self.assertIn("NEW_RIVALS", suggestions[0]["reply"])
        self.assertNotIn("OLD_RIVALS", suggestions[0]["reply"])
        self.assertNotIn("EXPIRED", suggestions[0]["reply"])
        self.assertIn("https://rbxcodes.online/codes/", suggestions[0]["reply"])
        self.assertTrue(all(item["fallback"] for item in suggestions))
        self.assertEqual(searches[0]["url"], "https://x.com/search?q=roblox%20codes&f=live")
        self.assertIn("RIVALS%20codes", searches[2]["url"])

        subject, body = run_x_reply_list.render_html_email(suggestions, ["X HTTP 429"], searches=searches)
        self.assertIn("8 Vorschläge", subject)
        self.assertIn("Live-Suchen auf X", body)
        self.assertIn("Kopiere einen passenden Text", body)
        self.assertNotIn("OLD_RIVALS", body)
        self.assertIn("fisch", body)
        self.assertNotIn("<pre", body)
        self.assertIn("white-space:pre-wrap", body)
        self.assertIn("Nichts wird automatisch gepostet", body)

    def test_fallback_uses_selina_texts_and_rotates_daily(self):
        self.assertEqual(len(run_x_reply_list.FALLBACK_REPLY_TEMPLATES), 8)
        games = [_sample_game("rivals", "RIVALS", [{"code": "NEW_RIVALS", "status": "active", "addedAt": "2026-12-21T18:00:00Z"}])]
        a, _ = run_x_reply_list.build_fallback_suggestions(games, rotation=3)
        b, _ = run_x_reply_list.build_fallback_suggestions(games, rotation=3)
        c, _ = run_x_reply_list.build_fallback_suggestions(games, rotation=4)
        self.assertEqual([x["reply"] for x in a], [x["reply"] for x in b])
        self.assertEqual(a[1]["reply"], c[0]["reply"])
        self.assertTrue(a[0]["reply"].startswith(run_x_reply_list.FALLBACK_REPLY_TEMPLATES[3].format(game="RIVALS", link="https://rbxcodes.online/codes/rivals")))
        self.assertNotIn("{", a[0]["reply"])

    def test_fallback_without_active_codes_returns_empty(self):
        games = [_sample_game("empty-game", "Empty Game", [
            {"code": "DEAD", "status": "expired", "addedAt": "2026-12-21T18:00:00Z"}
        ])]
        suggestions, searches = run_x_reply_list.build_fallback_suggestions(games)
        self.assertEqual(suggestions, [])
        self.assertEqual(searches, [])


    def test_send_via_mailer_posts_bearer_json(self):
        captured = {}

        class FakeResp:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self):
                return b'{"ok": true, "messageId": "msg-123"}'

        def fake_opener(req, timeout=30):
            captured["url"] = req.full_url
            captured["auth"] = req.get_header("Authorization")
            captured["ctype"] = req.get_header("Content-type")
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeResp()

        res = run_x_reply_list.send_via_mailer(
            "Test Subject",
            "<h1>Hello</h1>",
            mailer_url="https://rbx-mailer.example.workers.dev/send",
            mailer_secret="top-secret-token",
            opener=fake_opener,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(captured["url"], "https://rbx-mailer.example.workers.dev/send")
        self.assertEqual(captured["auth"], "Bearer top-secret-token")
        self.assertEqual(captured["ctype"], "application/json")
        self.assertEqual(captured["body"]["subject"], "Test Subject")
        self.assertEqual(captured["body"]["html"], "<h1>Hello</h1>")


if __name__ == "__main__":
    unittest.main()
