import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "social"))

import run_instagram  # noqa: E402
import run_tiktok  # noqa: E402
import run_x_pinterest  # noqa: E402
from buffer_client import BufferClient  # noqa: E402


def game(slug, codes):
    return {
        "slug": slug,
        "name": slug.replace("-", " ").title(),
        "codes": [{"code": c, "reward": "Gems"} for c in codes],
        "activeCount": len(codes),
        "universeId": 1,
        "url": f"https://rbxcodes.online/codes/{slug}",
    }


class FakeClient(BufferClient):
    def __init__(self, free=10):
        self.token = "test"
        self.free = free
        self.created = []
        self.uploads = []

    def free_slots(self, organization_id, channel_id, limit=10):
        return self.free

    def upload_file(self, path, organization_id):
        self.uploads.append(str(path))
        return {"id": "asset-1", "status": "ready"}

    def create_post(self, **kwargs):
        self.created.append(kwargs)
        return {"id": f"post-{len(self.created)}", "status": "scheduled"}


class PipelineTests(unittest.TestCase):
    def _args(self, root, dry_run=True):
        return SimpleNamespace(root=str(root), dry_run=dry_run, skip_render=True, offline=True, kind=None)

    def test_missing_secret_exits_cleanly(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BUFFER_API_KEY_MAIN", None)
            os.environ.pop("BUFFER_API_KEY_IG", None)
            self.assertEqual(run_x_pinterest.main(["--dry-run", "--offline", "--skip-render"]), 0)
            self.assertEqual(run_tiktok.main([]), 0)
            self.assertEqual(run_instagram.main([]), 0)

    def test_x_pinterest_dry_run_does_not_write_state(self):
        games = [game("fisch", ["A", "B", "C"]), game("rivals", ["D", "E", "F", "G"])]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "data" / "social-state"
            state_dir.mkdir(parents=True)
            state_path = state_dir / "x_posted_codes.json"
            state_path.write_text("{}\n", encoding="utf-8")
            result = run_x_pinterest.run(self._args(root, dry_run=True), games=games)
            self.assertEqual(result["selected"], ["fisch", "rivals"])
            self.assertTrue(result["dryRun"])
            self.assertEqual(json.loads(state_path.read_text()), {})

    def test_x_pinterest_respects_queue_cap_and_posts_both_channels(self):
        games = [game("fisch", ["A", "B", "C"])]
        client = FakeClient(free=1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "data" / "social-state"
            state_dir.mkdir(parents=True)
            (state_dir / "x_posted_codes.json").write_text("{}\n", encoding="utf-8")
            result = run_x_pinterest.run(self._args(root, dry_run=False), client=client, games=games)
            self.assertEqual(len(result["posted"]), 1)
            self.assertEqual(len(client.created), 2)
            saved = json.loads((state_dir / "x_posted_codes.json").read_text())
            self.assertEqual(saved["fisch"], ["A", "B", "C"])

        full = FakeClient(free=0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data" / "social-state").mkdir(parents=True)
            (root / "data" / "social-state" / "x_posted_codes.json").write_text("{}\n", encoding="utf-8")
            result = run_x_pinterest.run(self._args(root, dry_run=False), client=full, games=games)
            self.assertEqual(result["skipped"], ["queues full"])
            self.assertEqual(full.created, [])

    def test_tiktok_dry_run_selects_one_game(self):
        games = [game("fisch", ["A", "B", "C"]), game("rivals", ["D", "E", "F"])]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "data" / "social-state"
            state_dir.mkdir(parents=True)
            (state_dir / "tiktok_posted_codes.json").write_text('{"posts":[]}\n', encoding="utf-8")
            result = run_tiktok.run(self._args(root, dry_run=True), games=games)
            self.assertEqual(result["selected"], ["fisch"])
            self.assertTrue(result["posted"][0]["dryRun"])

    def test_instagram_feed_and_reel_slots(self):
        from datetime import datetime, timezone

        games = [game("fisch", ["A", "B", "C"]), game("rivals", ["D", "E", "F"]), game("gpo", ["G", "H", "I"])]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "data" / "social-state"
            state_dir.mkdir(parents=True)
            (state_dir / "instagram_posted_codes.json").write_text("{}\n", encoding="utf-8")
            reel = run_instagram.run(
                self._args(root, dry_run=True),
                games=games,
                now=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(reel["kind"], "reel")
            self.assertEqual(reel["selected"], ["fisch"])
            feed = run_instagram.run(
                self._args(root, dry_run=True),
                games=games,
                now=datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(feed["kind"], "feed")
            self.assertEqual(feed["selected"], ["fisch", "rivals", "gpo"])
