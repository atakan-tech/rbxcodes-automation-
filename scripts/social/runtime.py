"""Shared CLI helpers for the three social workflows."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from paths import REPO_ROOT


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root")
    parser.add_argument("--dry-run", action="store_true", help="Select and render without posting")
    parser.add_argument("--skip-render", action="store_true", help="Skip media rendering (tests)")
    parser.add_argument("--offline", action="store_true", help="Do not fetch the live codes feed")


def env_token(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def missing_secret_exit(name: str) -> int:
    print(f"{name} is not set. Skipping this run without posting.")
    return 0


def load_state(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def utc_stamp() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
