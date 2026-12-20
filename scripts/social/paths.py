"""Repo-relative paths for the social pipelines."""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
FONTS_DIR = HERE / "fonts"
STATE_DIR = REPO_ROOT / "data" / "social-state"
OUTPUT_DIR = REPO_ROOT / "output" / "social"
CODES_JSON = REPO_ROOT / "data" / "codes.json"
CATALOG_JSON = REPO_ROOT / "config" / "games-catalog.json"
SITE_JSON = REPO_ROOT / "config" / "site.json"
LIVE_CODES_URL = "https://rbxcodes.online/codes.json"

X_STATE = STATE_DIR / "x_posted_codes.json"
TIKTOK_STATE = STATE_DIR / "tiktok_posted_codes.json"
INSTAGRAM_STATE = STATE_DIR / "instagram_posted_codes.json"
