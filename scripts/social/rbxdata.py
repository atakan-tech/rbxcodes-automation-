"""Read-only data helpers for the rbxcodes.online YouTube pipeline.

Reads the game catalog straight out of worker.js (local checkout, no Worker requests,
0 KV writes) and queries the free public Roblox APIs for live player counts, official
in-game preview videos (GamePreviewVideo), and full-resolution screenshots.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SITE = "https://rbxcodes.online"
UA = "Mozilla/5.0 (rbxcodes-youtube-pipeline; +https://rbxcodes.online)"
BT = chr(96)

# Extracts JS object/array literals from worker.js and evaluates them with Node
# (Node is preinstalled on GitHub's ubuntu runners). Read-only.
_NODE_EXTRACT = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const BT = String.fromCharCode(96);
function grab(marker, open) {
  const i = src.indexOf(marker); if (i < 0) throw new Error('marker missing: ' + marker);
  const s = src.indexOf(open, i);
  let depth = 0, inStr = null, esc = false;
  for (let j = s; j < src.length; j++) {
    const c = src[j];
    if (inStr) { if (esc) esc = false; else if (c === '\\') esc = true; else if (c === inStr) inStr = null; continue; }
    if (c === '"' || c === "'" || c === BT) { inStr = c; continue; }
    if (c === '/' && src[j + 1] === '/') { while (j < src.length && src[j] !== '\n') j++; continue; }
    if (c === '{' || c === '[') depth++;
    if (c === '}' || c === ']') { depth--; if (depth === 0) return src.slice(s, j + 1); }
  }
  throw new Error('unterminated literal: ' + marker);
}
const code = (value, status, addedAt, rewardKey, sources, level) => ({ code: value, status, addedAt, rewardKey, sources, ...(level ? { level } : {}) });
const cat = eval('(' + grab('var codesCatalog = {', '{') + ')');
const msgs = JSON.parse(grab('var messages_default = {', '{'));
const editorial = eval('(' + grab('var editorial_default = {', '{') + ')');
let pack = { redeemSteps: [] };
try { pack = JSON.parse(grab('var W58_PACK = {', '{')); } catch (e) {}
let w92 = [];
try { w92 = eval(grab('for (const item of [{"gameSlug":"grow-a-garden-2"', '[')); } catch (e) {}
let w93 = {};
try { w93 = JSON.parse(grab('var W93_STEPS = {', '{')); } catch (e) {}
const w58 = {};
for (const it of [...(pack.redeemSteps || []), ...w92]) if (it && it.hasCodeSystem && it.steps) w58[it.gameSlug] = it;
process.stdout.write(JSON.stringify({ catalog: cat, en: msgs.en, editorial, w58, w93 }));
"""


def http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def http_json(url: str, timeout: int = 30):
    return json.loads(http_get(url, timeout).decode("utf-8"))


def load_site_data(worker_path: Path | None = None) -> dict:
    worker_path = Path(worker_path or os.environ.get("WORKER_JS") or (REPO / "worker.js"))
    node = shutil.which("node")
    if not node:
        raise SystemExit("node wird zum Lesen von worker.js benoetigt (auf GitHub-Runnern vorhanden).")
    out = subprocess.run([node, "-e", _NODE_EXTRACT, str(worker_path)], capture_output=True, check=True)
    return json.loads(out.stdout)


def _clean_reward(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def redeem_steps(data: dict, slug: str) -> list[str]:
    """Same priority as the website: editorial steps > W58/W92 redeem steps > W93 steps."""
    en = data["en"]
    ed = (data.get("editorial") or {}).get(slug)
    if ed and ed.get("steps"):
        steps = [en.get(s.get("text"), "") for s in ed["steps"]]
        steps = [s for s in steps if s]
        if steps:
            return steps
    w58 = (data.get("w58") or {}).get(slug)
    if w58:
        st = w58["steps"]
        steps = st.get("en") if isinstance(st, dict) else st
        if steps:
            return list(steps)
    w93 = (data.get("w93") or {}).get(slug)
    if w93 and w93.get("en"):
        return list(w93["en"])
    name = slug.replace("-", " ").title()
    return [
        f"Launch {name} in Roblox.",
        "Open the game's menu or settings and find the Codes button.",
        "Paste the code exactly as shown.",
        "Press Redeem and collect your reward.",
    ]


def active_games(data: dict) -> list[dict]:
    """Games that currently have at least one code with status 'active'."""
    en = data["en"]
    games = []
    for g in data["catalog"]["games"]:
        active = [c for c in g.get("codes", []) if c.get("status") == "active"]
        if not active or not g.get("universeId"):
            continue
        codes = [{
            "code": c["code"],
            "reward": _clean_reward(en.get("r." + str(c.get("rewardKey", "")))),
            "level": c.get("level"),
            "addedAt": c.get("addedAt"),
        } for c in active]
        games.append({
            "slug": g["slug"],
            "name": g["name"],
            "universeId": g["universeId"],
            "placeId": g.get("placeId"),
            "codesUpdatedOn": g.get("codesUpdatedOn"),
            "requirements": [en.get(k, "") for k in g.get("requirementKeys", []) if en.get(k)],
            "codes": codes,
            "redeemSteps": redeem_steps(data, g["slug"]),
            "url": f"{SITE}/codes/{g['slug']}",
        })
    return games


def live_players(universe_ids: list[int]) -> dict[int, int]:
    result: dict[int, int] = {}
    ids = [str(u) for u in universe_ids]
    for i in range(0, len(ids), 50):
        chunk = ",".join(ids[i:i + 50])
        try:
            data = http_json(f"https://games.roblox.com/v1/games?universeIds={chunk}")
            for item in data.get("data", []):
                result[int(item["id"])] = int(item.get("playing") or 0)
        except Exception as e:  # noqa: BLE001
            print(f"WARN: Roblox Games API Fehler: {e}")
    return result


def rank_games(games: list[dict]) -> list[dict]:
    players = live_players([g["universeId"] for g in games])
    for g in games:
        g["playing"] = players.get(int(g["universeId"]), 0)
    games.sort(key=lambda g: (-g["playing"], -len(g["codes"]), g["name"].lower()))
    return games


def _download(url: str, dest: Path, min_bytes: int = 1000, timeout: int = 45) -> bool:
    try:
        dest.write_bytes(http_get(url, timeout=timeout))
        return dest.stat().st_size >= min_bytes
    except Exception as e:  # noqa: BLE001
        print(f"WARN: Download fehlgeschlagen {url}: {e}")
        return False


def _asset_cdn_url(asset_id: str | int) -> str | None:
    try:
        meta = http_json(f"https://assetdelivery.roblox.com/v2/assetId/{asset_id}", timeout=20)
        locs = meta.get("locations") or []
        if locs and locs[0].get("location"):
            return str(locs[0]["location"])
    except Exception as e:  # noqa: BLE001
        print(f"WARN: assetdelivery Fehler fuer {asset_id}: {e}")
    return None


def download_images(universe_id: int, out_dir: Path) -> dict:
    """Fetch official Roblox GamePreviewVideo (if available) + full-res 1024x576 screenshots + icon."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shots: list[str] = []
    preview_video: str | None = None

    # 1) Query official Roblox v2 media gallery for GamePreviewVideo + full-res imageIds
    media_items = []
    try:
        media = http_json(f"https://games.roblox.com/v2/games/{universe_id}/media", timeout=20)
        media_items = media.get("data") or []
    except Exception as e:  # noqa: BLE001
        print(f"WARN: Roblox Media v2 API Fehler: {e}")

    # 1a) Official GamePreviewVideo (60fps developer gameplay trailer, 0 EUR, no auth)
    for item in media_items:
        if item.get("assetType") == "GamePreviewVideo" and item.get("videoId"):
            vid_url = _asset_cdn_url(item["videoId"])
            if vid_url:
                vp = out_dir / "preview.webm"
                if _download(vid_url, vp, min_bytes=50_000, timeout=90):
                    preview_video = str(vp)
                    break

    # 1b) Full-resolution 1024x576 screenshots via assetdelivery
    img_ids = [
        item["imageId"]
        for item in media_items
        if item.get("assetType") == "Image" and item.get("imageId") and item.get("approved", True)
    ]
    for n, img_id in enumerate(img_ids[:6]):
        cdn = _asset_cdn_url(img_id)
        if not cdn:
            continue
        p = out_dir / f"hd_{n:02d}.png"
        if _download(cdn, p, min_bytes=5000, timeout=25):
            shots.append(str(p))

    # 2) Fallback to 768x432 thumbnails API if assetdelivery returned < 2 images
    if len(shots) < 2:
        try:
            data = http_json(
                "https://thumbnails.roblox.com/v1/games/multiget/thumbnails"
                f"?universeIds={universe_id}&countPerUniverse=8&defaults=true&size=768x432&format=Png&isCircular=false"
            )
            thumbs = (data.get("data") or [{}])[0].get("thumbnails") or []
            for n, t in enumerate(thumbs):
                if t.get("state") == "Completed" and t.get("imageUrl"):
                    p = out_dir / f"shot_{n:02d}.png"
                    if _download(t["imageUrl"], p):
                        shots.append(str(p))
        except Exception as e:  # noqa: BLE001
            print(f"WARN: Thumbnails API Fehler: {e}")

    # 3) Game Icon (512x512)
    icon = None
    try:
        data = http_json(
            f"https://thumbnails.roblox.com/v1/games/icons?universeIds={universe_id}&size=512x512&format=Png&isCircular=false"
        )
        item = (data.get("data") or [{}])[0]
        if item.get("imageUrl"):
            p = out_dir / "icon.png"
            if _download(item["imageUrl"], p):
                icon = str(p)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: Icons API Fehler: {e}")

    if not shots and icon:
        shots.append(icon)
    return {"screenshots": shots, "icon": icon, "preview_video": preview_video}


VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv")


def _clips_in(d: Path) -> list[Path]:
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)


def gameplay_clips(slug: str | None = None, preview_video: str | None = None) -> list[str]:
    """Gameplay clip priority:
    1. Local game clip: assets/gameplay/<slug>.mp4 (or <slug>/ folder)
    2. Official Roblox GamePreviewVideo (downloaded via v2/games/{universeId}/media)
    3. Local fallback clip: assets/gameplay/default*.mp4
    Returns [] if nothing matches -> official 1024x576 Roblox screenshots are used.
    """
    d = REPO / "assets" / "gameplay"
    if d.is_dir() and slug:
        for ext in VIDEO_EXTS:
            p = d / f"{slug}{ext}"
            if p.is_file():
                return [str(p)]
        sub = _clips_in(d / slug)
        sub = [p for p in sub if not p.stem.endswith("-redeem")]
        if sub:
            return [str(p) for p in sub]
    if preview_video and Path(preview_video).is_file():
        return [preview_video]
    if d.is_dir():
        defaults = [p for p in _clips_in(d) if p.stem.lower().startswith("default")]
        if defaults:
            return [str(defaults[0])]
    return []


def redeem_clip(slug: str | None) -> str | None:
    """Optional screen recording of the redeem menu: assets/gameplay/<slug>-redeem.mp4."""
    if not slug:
        return None
    d = REPO / "assets" / "gameplay"
    for ext in VIDEO_EXTS:
        p = d / f"{slug}-redeem{ext}"
        if p.is_file():
            return str(p)
    return None
