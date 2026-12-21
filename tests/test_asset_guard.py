import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "social"))

import asset_guard  # noqa: E402
try:
    import render_tiktok  # noqa: E402
except ModuleNotFoundError as exc:  # Pillow missing in lightweight CI jobs
    raise unittest.SkipTest(f"render_tiktok unavailable: {exc}")


class AssetGuardTests(unittest.TestCase):
    def test_accepts_matching_game_binding(self):
        meta = {
            "game": "fisch",
            "universe_id": 5750914919,
            "bg_source": "roblox_screenshots_ken_burns:fisch:5750914919",
            "asset_binding": asset_guard.build_asset_binding(
                game_slug="fisch",
                game_name="Fisch",
                universe_id=5750914919,
                bg_kind="roblox_screenshots_ken_burns",
                bg_source="roblox_screenshots_ken_burns:fisch:5750914919",
                shots_count=4,
            ),
        }
        ok, _ = asset_guard.verify_asset_game_binding(meta, expected_slug="fisch", expected_universe_id=5750914919)
        self.assertTrue(ok)

    def test_rejects_cross_game_mp4(self):
        meta = {
            "game": "fisch",
            "universe_id": 5750914919,
            "bg_source": "assets/gameplay/anime-pixel-legends.mp4",
            "asset_binding": asset_guard.build_asset_binding(
                game_slug="fisch",
                game_name="Fisch",
                universe_id=5750914919,
                bg_kind="local_game_clip",
                bg_source="assets/gameplay/anime-pixel-legends.mp4",
            ),
        }
        ok, msg = asset_guard.verify_asset_game_binding(meta, expected_slug="fisch")
        self.assertFalse(ok)
        self.assertIn("does not belong to game", msg)

    def test_rejects_mismatched_bg_slug_and_universe(self):
        meta = {
            "game": "blox-fruits",
            "universe_id": 994732206,
            "bg_source": "roblox_screenshots_ken_burns:rivals:6035872082",
            "asset_binding": asset_guard.build_asset_binding(
                game_slug="blox-fruits",
                game_name="Blox Fruits",
                universe_id=994732206,
                bg_kind="roblox_screenshots_ken_burns",
                bg_source="roblox_screenshots_ken_burns:rivals:6035872082",
                bg_game_slug="rivals",
                bg_universe_id=6035872082,
            ),
        }
        ok, _ = asset_guard.verify_asset_game_binding(meta, expected_slug="blox-fruits")
        self.assertFalse(ok)

    def test_tiktok_never_falls_back_to_other_game_mp4(self):
        orig_dir = render_tiktok.GAMEPLAY_DIR
        orig_valid = render_tiktok.is_valid_video
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                (tmp_p / "anime-pixel-legends.mp4").write_bytes(b"fake" * 5000)
                (tmp_p / "generic_01.mp4").write_bytes(b"fake" * 5000)
                render_tiktok.GAMEPLAY_DIR = tmp_p
                render_tiktok.is_valid_video = lambda p: bool(p and Path(p).exists())
                self.assertIsNone(render_tiktok.resolve_gameplay_video("fisch"))
                (tmp_p / "fisch").mkdir()
                own = tmp_p / "fisch" / "vertical.mp4"
                own.write_bytes(b"fake" * 5000)
                self.assertEqual(render_tiktok.resolve_gameplay_video("fisch"), own)
        finally:
            render_tiktok.GAMEPLAY_DIR = orig_dir
            render_tiktok.is_valid_video = orig_valid


if __name__ == "__main__":
    unittest.main()
