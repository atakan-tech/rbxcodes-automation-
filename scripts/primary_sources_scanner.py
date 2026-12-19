#!/usr/bin/env python3
"""Run the 0-EUR primary-sources Roblox code discovery pipeline.

Scans all ~3,200+ catalog games via Roblox Games Batch API, prioritized
Roblox Group Shouts, official developer social links (X, YouTube, Discord,
Trello), and public Trello .json boards. Writes:
  - data/primary-sources-index.json
  - data/primary-source-candidates.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rbxlib.primary_sources import run_primary_sources_scan
from rbxlib.runtime import repo_root_from


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="Repository root")
    parser.add_argument("--batch-size", type=int, default=50, help="Roblox Games API batch size (default 50)")
    parser.add_argument("--max-groups", type=int, default=120, help="Max Roblox groups to query per run")
    parser.add_argument("--max-trello", type=int, default=60, help="Max public Trello boards to query per run")
    parser.add_argument("--max-runtime", type=float, default=180.0, help="Soft runtime budget in seconds")
    parser.add_argument("--pause", type=float, default=0.2, help="Seconds to pause between API calls")
    parser.add_argument("--smoke", action="store_true", help="Quick smoke test on 25 games")
    args = parser.parse_args(argv)

    root = args.root or repo_root_from(__file__)
    stats = run_primary_sources_scan(
        root,
        batch_size=args.batch_size,
        max_groups=args.max_groups,
        max_trello_boards=args.max_trello,
        max_runtime_seconds=args.max_runtime,
        request_pause=args.pause,
        smoke=args.smoke,
    )
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
