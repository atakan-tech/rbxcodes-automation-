#!/usr/bin/env python3
"""Strict game-to-asset binding & pre-upload guard for YouTube Shorts and Long-Form videos.

Ensures every video/thumbnail asset belongs to the video's exact game (slug + universe_id)
and aborts uploads immediately if a cross-game mismatch is ever detected.
"""
from __future__ import annotations

import re
from pathlib import Path

VALID_BG_KINDS = {
    "local_game_clip",
    "cc_by_game_clip",
    "roblox_preview_video",
    "roblox_screenshots_ken_burns",
    "roblox_icon_ken_burns",
    "branded_neutral_fallback",
    "override_clip",
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").strip().lower()).strip("-")


def build_asset_binding(
    *,
    game_slug: str,
    game_name: str,
    universe_id: int | None,
    bg_kind: str,
    bg_source: str,
    bg_game_slug: str | None = None,
    bg_universe_id: int | None = None,
    thumbnail_game_slug: str | None = None,
    thumbnail_universe_id: int | None = None,
    shots_count: int = 0,
) -> dict:
    slug = str(game_slug or "").strip()
    uid = int(universe_id) if universe_id else None
    return {
        "game_slug": slug,
        "game_name": str(game_name or slug),
        "universe_id": uid,
        "bg_kind": str(bg_kind or ""),
        "bg_source": str(bg_source or ""),
        "bg_game_slug": str(bg_game_slug or slug),
        "bg_universe_id": int(bg_universe_id) if bg_universe_id else uid,
        "thumbnail_game_slug": str(thumbnail_game_slug or slug),
        "thumbnail_universe_id": int(thumbnail_universe_id) if thumbnail_universe_id else uid,
        "shots_count": int(shots_count),
    }


def _video_source_matches_slug(bg_source: str, slug: str) -> bool:
    """Verify that any .mp4 path/filename in bg_source belongs to slug, never another game."""
    raw = str(bg_source or "").strip()
    if not raw.lower().endswith(".mp4"):
        return True
    p = Path(raw)
    slug_norm = _norm(slug)
    stem_norm = _norm(p.stem)
    parts_norm = [_norm(part) for part in p.parts]
    if not slug_norm:
        return False
    # Exact stem match or prefixed with slug (e.g. fisch.mp4, fisch-landscape.mp4, fisch_kenburns.mp4)
    if stem_norm == slug_norm or stem_norm.startswith(f"{slug_norm}-"):
        return True
    # Stored inside a per-game directory named <slug> (e.g. assets/gameplay/fisch/vertical.mp4 or media/fisch/preview.mp4)
    if slug_norm in parts_norm[:-1] and stem_norm in {"vertical", "landscape", "preview", "preview-land", "kenburns"}:
        return True
    return False


def verify_asset_game_binding(
    meta: dict,
    *,
    expected_slug: str | None = None,
    expected_universe_id: int | None = None,
) -> tuple[bool, str]:
    """Validate that metadata.json proves all visual assets belong to the video's game."""
    if not isinstance(meta, dict):
        return False, "metadata is not a dict"
    slug = str(meta.get("game") or "").strip()
    if not slug:
        return False, "metadata missing 'game' slug"
    if expected_slug and _norm(slug) != _norm(expected_slug):
        return False, f"metadata game '{slug}' != expected '{expected_slug}'"

    binding = meta.get("asset_binding")
    if not isinstance(binding, dict):
        return False, f"metadata for '{slug}' missing required 'asset_binding' block"

    b_slug = str(binding.get("game_slug") or "").strip()
    bg_slug = str(binding.get("bg_game_slug") or "").strip()
    th_slug = str(binding.get("thumbnail_game_slug") or "").strip()
    if _norm(b_slug) != _norm(slug):
        return False, f"asset_binding.game_slug '{b_slug}' != video game '{slug}'"
    if _norm(bg_slug) != _norm(slug):
        return False, f"asset_binding.bg_game_slug '{bg_slug}' != video game '{slug}'"
    if _norm(th_slug) != _norm(slug):
        return False, f"asset_binding.thumbnail_game_slug '{th_slug}' != video game '{slug}'"

    uid = expected_universe_id or meta.get("universe_id")
    if uid:
        uid = int(uid)
        for key in ("universe_id", "bg_universe_id", "thumbnail_universe_id"):
            val = binding.get(key)
            if val is not None and int(val) != uid:
                return False, f"asset_binding.{key} ({val}) != video universe_id ({uid})"

    bg_kind = str(binding.get("bg_kind") or "").strip()
    if bg_kind not in VALID_BG_KINDS:
        return False, f"invalid asset_binding.bg_kind '{bg_kind}'"

    bg_source = str(binding.get("bg_source") or meta.get("bg_source") or "").strip()
    if not bg_source:
        return False, "asset_binding.bg_source is empty"
    if bg_kind != "override_clip" and not _video_source_matches_slug(bg_source, slug):
        return False, f"bg_source '{bg_source}' does not belong to game '{slug}'"

    return True, f"ok ({slug}: {bg_kind} -> {bg_source})"


def assert_asset_game_binding(
    meta: dict,
    *,
    expected_slug: str | None = None,
    expected_universe_id: int | None = None,
) -> str:
    ok, msg = verify_asset_game_binding(
        meta,
        expected_slug=expected_slug,
        expected_universe_id=expected_universe_id,
    )
    if not ok:
        slug = meta.get("game", "unknown") if isinstance(meta, dict) else "unknown"
        raise SystemExit(f"[GUARD ABORT] Asset/game mismatch for '{slug}': {msg}")
    return msg
