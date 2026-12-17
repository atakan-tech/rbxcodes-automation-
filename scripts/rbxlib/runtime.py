"""Small shared bits for the three collector scripts."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

from rbxlib.io import load_json


def configure_path():
    scripts_dir = Path(__file__).resolve().parents[1]
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))


def repo_root_from(file) -> Path:
    return Path(file).resolve().parents[1]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def load_site(root: Path) -> dict:
    site = load_json(
        root / "config" / "site.json",
        {"siteBaseUrl": "https://rbxcodes.online", "gamePathTemplate": "/codes/{slug}"},
    )
    return {
        "siteBaseUrl": site.get("siteBaseUrl") or "https://rbxcodes.online",
        "gamePathTemplate": site.get("gamePathTemplate") or "/codes/{slug}",
    }
