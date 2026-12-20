#!/usr/bin/env python3
"""Find trending Roblox games and add those that already publish real codes.

This is the scheduled discovery entry point. It reuses the shared discovery
pipeline so catalog writes, slug registries, and code extraction stay in one
place.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from discover_trending_games import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
