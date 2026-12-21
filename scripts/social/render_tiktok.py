#!/usr/bin/env python3
"""Rebuilt v10 YouTube Shorts Generator for @RobloxCodesDaily (0 EUR, 15-25s).

Features:
- Live codes from https://rbxcodes.online/codes.json with HTTP 429 retry/backoff
  and seamless local worker.js fallback (zero Worker failures).
- Strict 7-day per-game cooldown across publishes & video_publishes.
- Ranks eligible games by live concurrent Roblox players (trending first).
- Modern dark glass UI matching rbxcodes.online (#090D16 / #0F1626 / #4ADE80 / #FACC15),
  strict YouTube Shorts safe zones, zero tacky neon borders.
- Dynamic background: official Roblox GamePreviewVideo when available, else smooth
  Ken Burns zoom/pan over official Roblox screenshots (never a static frame).
- Voiceover (Kokoro primary, Edge-TTS fallback) reads punchy hook, top 2-3 codes + rewards,
  and short rbxcodes.online CTA — mixed with ducked BGM + pop/whoosh SFX at -14 LUFS.
- Metadata: "[Game] Codes – [Top Reward] FREE (Month Year)", description starting with
  rbxcodes.online link, <= 4 hashtags, and pinned comment payload.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

TT_HERE = Path(__file__).resolve().parent
HERE = TT_HERE
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

import asset_guard  # noqa: E402
import rbxdata  # noqa: E402
import voice as voice_mod  # noqa: E402
from site_slugs import canonical_slug, fix_url

SITE = "https://rbxcodes.online"
CODES_JSON_URL = f"{SITE}/codes.json"
DEFAULT_STATE_FILE = REPO / "data" / "social-state" / "tiktok_posted_codes.json"
CFG_FILE = HERE / "pipeline_config.json"

FONTS_DIR = HERE / "fonts"
PIPE_AUDIO = HERE / "assets" / "audio"
REPO_AUDIO = REPO / "assets" / "audio"
GAMEPLAY_DIR = REPO / "assets" / "gameplay"

BGM_PATH = (PIPE_AUDIO / "hype-loop.mp3") if (PIPE_AUDIO / "hype-loop.mp3").exists() else (REPO_AUDIO / "beat.mp3")
POP_SFX = REPO_AUDIO / "pop.wav"
WHOOSH_SFX = REPO_AUDIO / "whoosh.wav"

W, H, FPS = 1080, 1920, 30

# Strict YouTube Shorts Safe Zones
SAFE_TOP = 180
SAFE_BOTTOM = 340
SAFE_LEFT = 60
SAFE_RIGHT = 940  # leaves 140px clear on right for YT icons
SAFE_W = SAFE_RIGHT - SAFE_LEFT
SAFE_CX = (SAFE_LEFT + SAFE_RIGHT) // 2

# Theme colors matching rbxcodes.online
C_BG = (9, 13, 22)           # #090D16
C_SURFACE = (15, 22, 38)     # #0F1626
C_EMERALD = (74, 222, 128)   # #4ADE80
C_CYAN = (56, 189, 248)      # #38BDF8
C_GOLD = (250, 204, 21)      # #FACC15
C_TEXT = (248, 250, 252)     # #F8FAFC
C_MUTED = (148, 163, 184)    # #94A3B8


def load_cfg() -> dict:
    if CFG_FILE.exists():
        return json.loads(CFG_FILE.read_text(encoding="utf-8"))
    return {}


def load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont:
    for name in candidates:
        p = FONTS_DIR / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                pass
    for fallback in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]:
        if Path(fallback).exists():
            return ImageFont.truetype(fallback, size)
    return ImageFont.load_default()


def font_sans_bold(size: int) -> ImageFont.FreeTypeFont:
    f = load_font(["PlusJakartaSans-VariableFont_wght.ttf", "Inter-VariableFont_opsz,wght.ttf"], size)
    try:
        f.set_variation_by_axes([800])
    except Exception:
        pass
    return f


def font_sans_semi(size: int) -> ImageFont.FreeTypeFont:
    f = load_font(["PlusJakartaSans-VariableFont_wght.ttf", "Inter-VariableFont_opsz,wght.ttf"], size)
    try:
        f.set_variation_by_axes([600])
    except Exception:
        pass
    return f


def font_mono_bold(size: int) -> ImageFont.FreeTypeFont:
    f = load_font(["GeistMono-VariableFont_wght.ttf"], size)
    try:
        f.set_variation_by_axes([800])
    except Exception:
        pass
    return f


def fetch_codes_json_with_retry(retries: int = 3) -> dict | None:
    """Fetch live codes.json with exponential backoff on HTTP 429/5xx. Returns None on failure."""
    headers = {
        "User-Agent": "Mozilla/5.0 (rbxcodes-youtube-pipeline/10.0; +https://rbxcodes.online)",
        "Accept": "application/json",
    }
    for attempt in range(retries):
        try:
            req = urllib.request.Request(CODES_JSON_URL, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = float(ra) if (ra and ra.isdigit()) else (2.5 * (2 ** attempt))
                wait = min(wait, 15.0)
                print(f"[codes.json] HTTP {e.code} — retrying in {wait:.1f}s (attempt {attempt + 1}/{retries})")
                time.sleep(wait)
                continue
            print(f"[codes.json] HTTP {e.code} — falling back to local worker.js")
            return None
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(2.0 * (attempt + 1))
                continue
            print(f"[codes.json] Fetch error ({e}) — falling back to local worker.js")
            return None
    return None


def load_merged_games(worker_js_override: str | None = None) -> list[dict]:
    """Combine live codes.json (with 429 fallback) and worker.js (for rich rewards & universeId)."""
    local_games: dict[str, dict] = {}
    worker_path = Path(worker_js_override) if worker_js_override else (REPO / "worker.js")
    if worker_path.exists():
        try:
            site_data = rbxdata.load_site_data(worker_path)
            for g in rbxdata.active_games(site_data):
                local_games[g["slug"]] = g
        except Exception as e:
            print(f"[worker.js] Warning: could not parse local catalog ({e})")
    if not local_games:
        try:
            from games import games_from_repo_codes  # local fallback when worker.js is absent
            for g in games_from_repo_codes(REPO):
                local_games[g["slug"]] = g
        except Exception as e:
            print(f"[codes.json] Warning: could not load repo codes ({e})")

    live = fetch_codes_json_with_retry(retries=3)
    merged: list[dict] = []

    if live and isinstance(live.get("games"), list):
        for lg in live["games"]:
            slug = lg.get("slug")
            if not slug:
                continue
            loc = local_games.get(slug, {})
            loc_rewards = {c["code"].upper(): c.get("reward", "") for c in loc.get("codes", [])}
            codes = []
            for c in lg.get("codes", []):
                code_str = str(c.get("code", "")).strip()
                if not code_str:
                    continue
                rew = str(c.get("reward") or "").strip() or loc_rewards.get(code_str.upper(), "")
                codes.append({
                    "code": code_str,
                    "reward": rew,
                    "addedAt": c.get("addedAt") or "",
                })
            if not codes:
                continue
            merged.append({
                "slug": slug,
                "name": lg.get("name") or loc.get("name") or slug.replace("-", " ").title(),
                "universeId": loc.get("universeId"),
                "placeId": loc.get("placeId"),
                "codes": codes,
                "url": f"{SITE}/codes/{canonical_slug(slug)}",
            })
        # Also include local games not in top-150 codes.json if needed
        seen = {g["slug"] for g in merged}
        for slug, g in local_games.items():
            if slug not in seen:
                merged.append(g)
    elif local_games:
        merged = list(local_games.values())
    else:
        raise RuntimeError("No games available from either live codes.json or local worker.js")

    return merged


def filter_good_codes(codes: list[dict]) -> list[dict]:
    """Filter out joke/'nothing' codes and sort best rewards first."""
    bad = re.compile(r"\b(nothing|troll|joke|fake|none|n/a)\b", re.I)
    good = []
    for c in codes:
        code_s = str(c.get("code", "")).strip()
        rew_s = str(c.get("reward", "")).strip()
        if not code_s or len(code_s) > 28 or bad.search(rew_s):
            continue
        good.append({"code": code_s, "reward": rew_s, "addedAt": c.get("addedAt", "")})

    def score(c: dict) -> tuple[int, int, int]:
        r = c["reward"]
        has_num = 1 if re.search(r"\d", r) else 0
        has_rew = 1 if (r and r.lower() != "free rewards") else 0
        short_code = 1 if len(c["code"]) <= 16 else 0
        return (has_rew, has_num, short_code)

    good.sort(key=score, reverse=True)
    return good


def recent_cooldown_slugs(state_file: Path, cooldown_days: int = 7) -> set[str]:
    if not state_file.exists():
        return set()
    try:
        st = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return set()
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=cooldown_days)
    blocked: set[str] = set()
    for key in ("publishes", "video_publishes"):
        for item in st.get(key, []):
            slug = str(item.get("slug") or "").strip()
            at = str(item.get("at") or "").strip()
            if not slug or not at:
                continue
            try:
                ts = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
                if ts >= cutoff:
                    blocked.add(slug)
            except Exception:
                pass
    return blocked


def extract_top_reward(codes: list[dict]) -> str:
    """Turn the best code reward into a punchy short badge (e.g. '2X EXP & BOOSTS' or '450K GEMS')."""
    for c in codes:
        r = (c.get("reward") or "").strip()
        if not r or r.lower() in ("free rewards", "free reward", "in-game reward"):
            continue
        # Clean filler phrases
        short = re.sub(r"^(Free|Redeem for|Grants?|Gives?)\s+", "", r, flags=re.I).strip()
        short = re.split(r"[,;/]", short)[0].strip(" .!–-")
        if 3 <= len(short) <= 24:
            return short.upper()
        words = short.split()[:3]
        cand = " ".join(words).strip(" -–,")
        if cand:
            return cand.upper()
    return f"{len(codes)} WORKING CODES"


def format_players(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M PLAYING"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K PLAYING"
    if n > 0:
        return f"{n} PLAYING"
    return "TRENDING NOW"


def draw_rounded_glass(
    img: Image.Image,
    box: tuple[int, int, int, int],
    radius: int = 32,
    fill: tuple[int, int, int, int] = (15, 22, 38, 232),
    outline: tuple[int, int, int, int] = (248, 250, 252, 38),
    shadow: bool = True,
) -> None:
    x1, y1, x2, y2 = box
    if shadow:
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle((x1, y1 + 14, x2, y2 + 18), radius=radius, fill=(0, 0, 0, 145))
        sh = sh.filter(ImageFilter.GaussianBlur(18))
        img.alpha_composite(sh)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=2)
    img.alpha_composite(overlay)


def fit_text(draw: ImageDraw.ImageDraw, text: str, font_fn, max_w: int, start_size: int, min_size: int = 28):
    size = start_size
    while size >= min_size:
        f = font_fn(size)
        bbox = draw.textbbox((0, 0), text, font=f)
        if (bbox[2] - bbox[0]) <= max_w:
            return f
        size -= 3
    return font_fn(min_size)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: int = 2) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textbbox((0, 0), test, font=font)[2] <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) == max_lines - 1:
                break
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def render_header(canvas: Image.Image, game_name: str, playing: int, icon_path: Path | None) -> None:
    """Clean top header inside YouTube Shorts safe zone."""
    draw = ImageDraw.Draw(canvas)
    card_top = SAFE_TOP + 10
    card_h = 136
    draw_rounded_glass(
        canvas,
        (SAFE_LEFT, card_top, SAFE_RIGHT, card_top + card_h),
        radius=28,
        fill=(15, 22, 38, 220),
        outline=(248, 250, 252, 32),
        shadow=True,
    )
    tx = SAFE_LEFT + 26
    if icon_path and icon_path.exists():
        try:
            ic = Image.open(icon_path).convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS)
            mask = Image.new("L", (96, 96), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, 96, 96), radius=20, fill=255)
            canvas.paste(ic, (SAFE_LEFT + 20, card_top + 20), mask)
            tx = SAFE_LEFT + 134
        except Exception:
            pass

    avail_w = SAFE_RIGHT - tx - 24
    f_name = fit_text(draw, game_name, font_sans_bold, avail_w, 46, 30)
    draw.text((tx, card_top + 24), game_name, font=f_name, fill=C_TEXT)

    # Subtle live playing badge
    badge_txt = f"●  {format_players(playing)}"
    f_sub = font_sans_semi(26)
    draw.text((tx, card_top + 82), badge_txt, font=f_sub, fill=C_EMERALD)


def make_hook_overlay(game_name: str, top_reward: str, total_codes: int, playing: int, icon_path: Path | None, month_year: str, out_png: Path) -> None:
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    render_header(canvas, game_name, playing, icon_path)
    draw = ImageDraw.Draw(canvas)

    # Center Hero Card
    cy1, cy2 = 620, 1260
    draw_rounded_glass(canvas, (SAFE_LEFT, cy1, SAFE_RIGHT, cy2), radius=36, fill=(15, 22, 38, 236))

    # Top verified pill
    pill_txt = f"VERIFIED • {month_year.upper()}"
    f_pill = font_sans_bold(28)
    pw = draw.textbbox((0, 0), pill_txt, font=f_pill)[2] + 54
    px1 = SAFE_CX - pw // 2
    draw_rounded_glass(canvas, (px1, cy1 + 52, px1 + pw, cy1 + 106), radius=26, fill=(74, 222, 128, 36), outline=(74, 222, 128, 120), shadow=False)
    draw.text((SAFE_CX, cy1 + 79), pill_txt, font=f_pill, fill=C_EMERALD, anchor="mm")

    # Giant gold reward hook
    hook_main = f"FREE {top_reward}!" if "CODE" not in top_reward and not top_reward.startswith("FREE") else f"{top_reward}!"
    f_hook = fit_text(draw, hook_main, font_sans_bold, SAFE_W - 80, 78, 44)
    lines = wrap_text(draw, hook_main, f_hook, SAFE_W - 80, max_lines=2)
    y_cursor = cy1 + 245 if len(lines) == 1 else cy1 + 205
    for line in lines:
        draw.text((SAFE_CX, y_cursor), line, font=f_hook, fill=C_GOLD, anchor="mm")
        y_cursor += 92

    # Subtitle
    sub = f"{total_codes} Working Codes Right Now"
    f_sub = font_sans_semi(38)
    draw.text((SAFE_CX, cy2 - 155), sub, font=f_sub, fill=C_TEXT, anchor="mm")

    # Subtle bottom domain pill
    dom = "rbxcodes.online"
    f_dom = font_sans_bold(30)
    draw.text((SAFE_CX, cy2 - 72), dom, font=f_dom, fill=C_CYAN, anchor="mm")

    canvas.save(out_png)


def make_code_overlay(
    game_name: str,
    playing: int,
    icon_path: Path | None,
    code_str: str,
    reward_str: str,
    idx: int,
    total: int,
    out_png: Path,
) -> None:
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    render_header(canvas, game_name, playing, icon_path)
    draw = ImageDraw.Draw(canvas)

    cy1, cy2 = 590, 1300
    draw_rounded_glass(canvas, (SAFE_LEFT, cy1, SAFE_RIGHT, cy2), radius=36, fill=(15, 22, 38, 238))

    # Code counter + segmented progress bar
    f_step = font_sans_bold(30)
    draw.text((SAFE_LEFT + 44, cy1 + 48), f"CODE {idx} OF {total}", font=f_step, fill=C_CYAN)

    bar_x1 = SAFE_LEFT + 44
    bar_x2 = SAFE_RIGHT - 44
    bar_y = cy1 + 104
    gap = 12
    seg_w = (bar_x2 - bar_x1 - gap * (total - 1)) // max(1, total)
    for i in range(total):
        sx1 = bar_x1 + i * (seg_w + gap)
        sx2 = sx1 + seg_w
        col = C_EMERALD if i < idx else (248, 250, 252, 42)
        draw.rounded_rectangle((sx1, bar_y, sx2, bar_y + 12), radius=6, fill=col)

    # Inset dark code box
    bx1, by1, bx2, by2 = SAFE_LEFT + 40, cy1 + 166, SAFE_RIGHT - 40, cy1 + 370
    draw_rounded_glass(canvas, (bx1, by1, bx2, by2), radius=26, fill=(9, 13, 22, 245), outline=(250, 204, 21, 95), shadow=False)
    f_code = fit_text(draw, code_str, font_mono_bold, (bx2 - bx1) - 48, 76, 36)
    draw.text(((bx1 + bx2) // 2, (by1 + by2) // 2), code_str, font=f_code, fill=C_GOLD, anchor="mm")

    # Reward section
    rew_display = reward_str.rstrip(".") if reward_str else "Free In-Game Rewards"
    f_lbl = font_sans_bold(26)
    draw.text((SAFE_CX, by2 + 56), "REWARD", font=f_lbl, fill=C_MUTED, anchor="mm")

    f_rew = fit_text(draw, rew_display, font_sans_bold, SAFE_W - 100, 46, 30)
    rlines = wrap_text(draw, rew_display, f_rew, SAFE_W - 100, max_lines=2)
    ry = by2 + 122 if len(rlines) == 1 else by2 + 106
    for rl in rlines:
        draw.text((SAFE_CX, ry), rl, font=f_rew, fill=C_EMERALD, anchor="mm")
        ry += 56

    # Footer micro-brand
    draw.text((SAFE_CX, cy2 - 48), "rbxcodes.online • 1-Click Copy", font=font_sans_semi(26), fill=C_MUTED, anchor="mm")

    canvas.save(out_png)


def make_follow_save_overlay(out_png: Path) -> None:
    """TikTok-native FOLLOW + SAVE end card (no YouTube branding)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, H], fill=(5, 8, 15, 120))
    draw_rounded_glass(img, (SAFE_LEFT, 640, SAFE_RIGHT, 1330), radius=48)
    d = ImageDraw.Draw(img)
    def ctext(y, txt, font, fill):
        bw = d.textbbox((0, 0), txt, font=font, stroke_width=6)
        d.text((SAFE_CX - (bw[2] - bw[0]) // 2, y), txt, font=font, fill=fill, stroke_width=6, stroke_fill=(0, 0, 0, 255))
    ctext(700, "FOLLOW + SAVE", font_sans_bold(104), C_GOLD + (255,))
    ctext(860, "FOLLOW FOR", font_sans_bold(76), C_TEXT + (255,))
    ctext(950, "DAILY CODES", font_sans_bold(76), C_EMERALD + (255,))
    d.rounded_rectangle([SAFE_LEFT + 70, 1110, SAFE_RIGHT - 70, 1250], radius=34, fill=C_CYAN + (255,))
    f = font_sans_bold(68)
    bw = d.textbbox((0, 0), "rbxcodes.online", font=f)
    d.text((SAFE_CX - (bw[2] - bw[0]) // 2, 1180 - (bw[3] - bw[1]) // 2 - bw[1]), "rbxcodes.online", font=f, fill=C_BG + (255,))
    img.save(out_png)


def make_outro_overlay(game_name: str, total_codes: int, playing: int, icon_path: Path | None, out_png: Path) -> None:
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    render_header(canvas, game_name, playing, icon_path)
    draw = ImageDraw.Draw(canvas)

    cy1, cy2 = 640, 1240
    draw_rounded_glass(canvas, (SAFE_LEFT, cy1, SAFE_RIGHT, cy2), radius=36, fill=(15, 22, 38, 238))

    f_top = font_sans_bold(44)
    draw.text((SAFE_CX, cy1 + 115), f"ALL {total_codes} WORKING CODES", font=f_top, fill=C_TEXT, anchor="mm")

    # Big emerald CTA pill
    pill_box = (SAFE_LEFT + 70, cy1 + 215, SAFE_RIGHT - 70, cy1 + 345)
    draw_rounded_glass(canvas, pill_box, radius=30, fill=(74, 222, 128, 245), outline=(74, 222, 128, 255), shadow=False)
    f_url = font_sans_bold(56)
    draw.text((SAFE_CX, cy1 + 280), "rbxcodes.online", font=f_url, fill=C_BG, anchor="mm")

    f_sub = font_sans_semi(34)
    draw.text((SAFE_CX, cy1 + 435), "Link in description & pinned comment", font=f_sub, fill=C_MUTED, anchor="mm")
    draw.text((SAFE_CX, cy1 + 500), "Updated daily • 100% Free", font=font_sans_bold(30), fill=C_CYAN, anchor="mm")

    canvas.save(out_png)


def prepare_bg_image(src_img: Path | None, dest_jpg: Path) -> None:
    """Create a rich, slightly darkened 1200x2134 background image ready for smooth Ken Burns zoom."""
    tw, th = 1200, 2134
    if src_img and src_img.exists():
        im = Image.open(src_img).convert("RGB")
        im = ImageOps.fit(im, (tw, th), method=Image.Resampling.LANCZOS)
        im = ImageEnhance.Brightness(im).enhance(0.62)
        im = ImageEnhance.Contrast(im).enhance(1.10)
    else:
        im = Image.new("RGB", (tw, th), C_BG)
    # Add dark gradient scrim top & bottom for readability
    grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(th):
        a = max(35, int(135 * (1.0 - y / 500.0))) if y < 500 else (
            max(35, int(155 * ((y - (th - 650)) / 650.0))) if y > (th - 650) else 35
        )
        gd.line([(0, y), (tw, y)], fill=(9, 13, 22, a))
    out = Image.alpha_composite(im.convert("RGBA"), grad).convert("RGB")
    out.save(dest_jpg, quality=92)



def is_valid_video(path: Path | None) -> bool:
    if not path or not path.exists() or path.stat().st_size < 10_000:
        return False
    try:
        out = subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height",
            "-of", "csv=p=0", str(path)
        ], text=True, stderr=subprocess.DEVNULL, timeout=10).strip()
        return bool(out)
    except Exception:
        return False


def fetch_roblox_thumbnails_fallback(universe_id: int, out_dir: Path) -> list[Path]:
    """Fallback to official Roblox thumbnails API if media gallery returned 0 shots."""
    out_dir.mkdir(parents=True, exist_ok=True)
    found: list[Path] = []
    try:
        url = f"https://thumbnails.roblox.com/v1/games/multiget/thumbnails?universeIds={universe_id}&countPerUniverse=5&defaults=true&size=768x432&format=Png&isCircular=false"
        data = rbxdata.http_json(url, timeout=15)
        items = (data.get("data") or [{}])[0].get("thumbnails") or []
        for i, item in enumerate(items[:4]):
            img_url = item.get("imageUrl")
            if not img_url:
                continue
            dest = out_dir / f"thumb_{i}.png"
            if rbxdata._download(img_url, dest, min_bytes=5000, timeout=20):
                found.append(dest)
    except Exception as e:
        print(f"[media] Thumbnail fallback warning: {e}")
    return found

def probe_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ], text=True).strip()
    return float(out)


def resolve_gameplay_video(slug: str, bg_override: str | None = None) -> Path | None:
    """Pick strictly game-matched Roblox gameplay: override -> per-game clip only.

    Never falls back to generic_*.mp4 or another game's .mp4. Returning None lets
    main() use the game's own official Roblox GamePreviewVideo or Roblox screenshots + Ken Burns.
    """
    if bg_override:
        p = Path(bg_override)
        if is_valid_video(p):
            return p
    if GAMEPLAY_DIR.exists():
        norm = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
        for cand in [slug, norm, norm.replace("-s-", "s-")]:
            for exact in (GAMEPLAY_DIR / cand / "vertical.mp4", GAMEPLAY_DIR / f"{cand}.mp4"):
                if is_valid_video(exact):
                    return exact
    return None


def render_segment(
    bg_media: Path,
    is_video_bg: bool,
    overlay_png: Path,
    duration: float,
    seg_idx: int,
    out_mp4: Path,
    bg_offset: float = 0.0,
) -> None:
    """Render one animated 1080x1920 30fps segment with dynamic background + crisp overlay fade-in."""
    frames = max(15, int(round(duration * FPS)))
    if is_video_bg:
        # Continuous smooth Roblox gameplay background: never combine -stream_loop -1 with -ss before -i
        bg_dur = max(1.0, probe_duration(bg_media))
        if bg_dur > duration + 0.5:
            seek_t = bg_offset % max(0.5, bg_dur - duration - 0.1)
            bg_in = ["-ss", f"{seek_t:.3f}", "-i", str(bg_media)]
            bg_trim = "setpts=PTS-STARTPTS,"
        else:
            bg_in = ["-stream_loop", "-1", "-i", str(bg_media)]
            bg_trim = f"trim=start={bg_offset % bg_dur:.3f}:duration={duration:.3f},setpts=PTS-STARTPTS,"
        vf = (
            f"[0:v]{bg_trim}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"eq=brightness=-0.12:contrast=1.06:saturation=1.08,fps={FPS}[bg];"
            f"[1:v]format=rgba,setpts=PTS-STARTPTS[ov];"
            f"[bg][ov]overlay=0:0:shortest=0[v]"
        )
        cmd = [
            "ffmpeg", "-y", *bg_in,
            "-loop", "1", "-i", str(overlay_png),
            "-t", f"{duration:.3f}",
            "-filter_complex", vf, "-map", "[v]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-an", str(out_mp4),
        ]
    else:
        # Smooth Ken Burns zoom/pan over prepared high-res screenshot (alternate zoom in / gentle pan)
        if seg_idx % 2 == 0:
            zp = f"zoompan=z='min(1.12,1.0+0.0009*on)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS}"
        else:
            zp = f"zoompan=z='max(1.0,1.10-0.0008*on)':x='iw/2-(iw/zoom/2)+sin(on/25)*18':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS}"
        vf = (
            f"[0:v]{zp}[bg];"
            f"[1:v]format=rgba[ov];"
            f"[bg][ov]overlay=0:0:shortest=1[v]"
        )
        cmd = [
            "ffmpeg", "-y", "-i", str(bg_media),
            "-loop", "1", "-i", str(overlay_png),
            "-t", f"{duration:.3f}",
            "-filter_complex", vf, "-map", "[v]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-an", str(out_mp4),
        ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_audio_mix(
    voice_clips: list[tuple[Path, float]],
    sfx_events: list[tuple[Path, float]],
    total_dur: float,
    out_wav: Path,
) -> None:
    """Mix voiceover clips + transition SFX + ducked BGM, mastered to -14 LUFS."""
    inputs: list[str] = []
    filter_parts: list[str] = []
    voice_labels: list[str] = []

    idx = 0
    for clip_path, start_s in voice_clips:
        inputs += ["-i", str(clip_path)]
        ms = int(round(start_s * 1000))
        lbl = f"v{idx}"
        filter_parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms}[{lbl}]")
        voice_labels.append(f"[{lbl}]")
        idx += 1

    # Combine all voice clips into [vox]
    if len(voice_labels) == 1:
        filter_parts.append(f"{voice_labels[0]}apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[vox]")
    else:
        filter_parts.append(
            f"{''.join(voice_labels)}amix=inputs={len(voice_labels)}:duration=longest:normalize=0,"
            f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[vox]"
        )

    # Split [vox] for sidechain + mix
    filter_parts.append("[vox]asplit=2[vox_sc][vox_mix]")

    # SFX track
    sfx_labels: list[str] = []
    for sfx_path, start_s in sfx_events:
        if not sfx_path.exists():
            continue
        inputs += ["-i", str(sfx_path)]
        ms = int(round(start_s * 1000))
        lbl = f"s{idx}"
        filter_parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=-8dB,adelay={ms}|{ms}[{lbl}]")
        sfx_labels.append(f"[{lbl}]")
        idx += 1

    # BGM with sidechain ducking
    mix_inputs = ["[vox_mix]"]
    if BGM_PATH.exists():
        inputs += ["-stream_loop", "-1", "-i", str(BGM_PATH)]
        bgm_idx = idx
        idx += 1
        fade_out_st = max(0.0, total_dur - 1.2)
        filter_parts.append(
            f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total_dur:.3f},"
            f"volume=-22dB,afade=t=in:st=0:d=0.4,afade=t=out:st={fade_out_st:.3f}:d=1.2[bgm_raw]"
        )
        filter_parts.append(
            "[bgm_raw][vox_sc]sidechaincompress=threshold=0.02:ratio=6:attack=15:release=260[bgm_duck]"
        )
        mix_inputs.append("[bgm_duck]")
    else:
        filter_parts.append("[vox_sc]anullsink")

    mix_inputs.extend(sfx_labels)
    filter_parts.append(
        f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=longest:normalize=0,"
        f"atrim=0:{total_dur:.3f},"
        f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    )

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", "[aout]", "-ar", "48000", "-ac", "2",
        "-c:a", "pcm_s16le", str(out_wav),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)



def _draw_outlined_text(
    d: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple,
    stroke_fill: tuple = (0, 0, 0, 255),
    stroke_width: int = 8,
    anchor: str = "mm",
) -> None:
    d.text(pos, text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill, anchor=anchor)


def _draw_thumbs_up(d: ImageDraw.ImageDraw, cx: int, cy: int, size: int, fill: tuple, outline: tuple = (0, 0, 0, 255)) -> None:
    """Crisp vector thumbs-up icon (no emoji font dependency)."""
    s = size / 48.0
    # Wrist cuff
    d.rounded_rectangle(
        [int(cx - 22*s), int(cy - 6*s), int(cx - 10*s), int(cy + 18*s)],
        radius=max(2, int(3*s)), fill=fill, outline=outline, width=max(2, int(3*s))
    )
    # Fist + thumb polygon
    poly = [
        (cx - 8*s, cy - 6*s),
        (cx - 2*s, cy - 22*s),
        (cx + 5*s, cy - 22*s),
        (cx + 4*s, cy - 8*s),
        (cx + 20*s, cy - 8*s),
        (cx + 22*s, cy + 2*s),
        (cx + 19*s, cy + 16*s),
        (cx - 8*s, cy + 18*s),
    ]
    d.polygon([(int(x), int(y)) for x, y in poly], fill=fill, outline=outline)


def _draw_play_icon(d: ImageDraw.ImageDraw, cx: int, cy: int, size: int, fill: tuple, outline: tuple = (0, 0, 0, 255)) -> None:
    """Crisp vector YouTube play triangle."""
    s = size / 44.0
    pts = [
        (int(cx - 12*s), int(cy - 16*s)),
        (int(cx + 18*s), int(cy)),
        (int(cx - 12*s), int(cy + 16*s)),
    ]
    d.polygon(pts, fill=fill, outline=outline)


def _spring_scale(t: float, t0: float, dur: float = 0.32) -> float:
    """Elastic pop-in overshoot (0 -> 1.16 -> 1.0)."""
    if t < t0:
        return 0.0
    u = min(1.0, (t - t0) / dur)
    if u >= 1.0:
        return 1.0
    # Smooth damped overshoot
    return 1.0 - math.exp(-7.0 * u) * math.cos(u * math.pi * 2.2)


def _draw_heart(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: float,
    fill: tuple,
    outline: tuple | None = None,
    outline_width: int = 0,
) -> None:
    """Smooth parametric TikTok-style vector heart centered at (cx, cy)."""
    pts: list[tuple[float, float]] = []
    steps = 72
    scale = radius / 16.0
    for i in range(steps):
        a = (2.0 * math.pi * i) / steps
        hx = 16.0 * (math.sin(a) ** 3)
        hy = -(13.0 * math.cos(a) - 5.0 * math.cos(2 * a) - 2.0 * math.cos(3 * a) - math.cos(4 * a))
        # Slight vertical centering offset (-1.2) so visual center aligns with cy
        pts.append((cx + hx * scale, cy + (hy - 1.2) * scale))
    if outline and outline_width > 0:
        d.polygon(pts, fill=fill, outline=outline)
        # Draw thicker crisp outline along curve
        d.line(pts + [pts[0]], fill=outline, width=outline_width, joint="curve")
    else:
        d.polygon(pts, fill=fill)


def _draw_bookmark(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: float,
    fill: tuple,
    outline: tuple | None = None,
) -> None:
    """Crisp TikTok-style bookmark/save ribbon centered at (cx, cy)."""
    hw = radius * 0.72
    hh = radius * 0.92
    notch = radius * 0.34
    pts = [
        (cx - hw, cy - hh),
        (cx + hw, cy - hh),
        (cx + hw, cy + hh),
        (cx, cy + hh - notch),
        (cx - hw, cy + hh),
    ]
    d.polygon(pts, fill=fill, outline=outline)


def _draw_plus(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    arm: float,
    color: tuple,
    thickness: int = 7,
) -> None:
    """Crisp rounded '+' icon centered at (cx, cy)."""
    ht = max(2, thickness // 2)
    r = max(2, ht)
    d.rounded_rectangle([int(cx - arm), int(cy - ht), int(cx + arm), int(cy + ht)], radius=r, fill=color)
    d.rounded_rectangle([int(cx - ht), int(cy - arm), int(cx + ht), int(cy + arm)], radius=r, fill=color)


def _draw_checkmark(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: float,
    color: tuple,
    width: int = 7,
) -> None:
    """Crisp vector checkmark centered at (cx, cy)."""
    pts = [
        (cx - radius * 0.44, cy + radius * 0.04),
        (cx - radius * 0.10, cy + radius * 0.38),
        (cx + radius * 0.48, cy - radius * 0.34),
    ]
    d.line(pts, fill=color, width=max(3, width), joint="curve")


def _draw_tap_ripple(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    t_rel: float,
    dur: float = 0.34,
    max_r: float = 82.0,
    color_rgb: tuple[int, int, int] = (255, 255, 255),
) -> None:
    """Expanding translucent tap ring signaling a click/tap."""
    if t_rel < 0.0 or t_rel > dur:
        return
    u = t_rel / dur
    ease = 1.0 - (1.0 - u) ** 3
    r = 16.0 + (max_r - 16.0) * ease
    alpha = int(215 * (1.0 - u) ** 1.4)
    w = max(2, int(8 * (1.0 - u * 0.6)))
    if alpha > 4:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color_rgb + (alpha,), width=w)


def _draw_sparkle_burst(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    t_rel: float,
    dur: float = 0.58,
    max_r: float = 115.0,
    count: int = 8,
    colors: tuple[tuple[int, int, int], ...] = (
        (254, 44, 85),    # TikTok red/pink #FE2C55
        (37, 244, 238),   # TikTok cyan #25F4EE
        (250, 204, 21),   # Gold #FACC15
        (255, 255, 255),  # White
    ),
) -> None:
    """Radial burst of crisp dots and 4-point sparkles."""
    if t_rel < 0.0 or t_rel > dur:
        return
    u = t_rel / dur
    ease = 1.0 - (1.0 - u) ** 2.6
    alpha = int(255 * max(0.0, 1.0 - u ** 1.5))
    if alpha <= 4:
        return
    for i in range(count):
        ang = (2.0 * math.pi * i) / count + 0.25
        dist = 24.0 + (max_r - 24.0) * ease
        px = cx + math.cos(ang) * dist
        py = cy + math.sin(ang) * dist
        col = colors[i % len(colors)] + (alpha,)
        pr = max(3.0, (11.0 if i % 2 == 0 else 7.5) * (1.0 - 0.55 * u))
        if i % 2 == 0:
            # 4-point sparkle star
            pts = [
                (px, py - pr * 1.45), (px + pr * 0.42, py - pr * 0.42),
                (px + pr * 1.45, py), (px + pr * 0.42, py + pr * 0.42),
                (px, py + pr * 1.45), (px - pr * 0.42, py + pr * 0.42),
                (px - pr * 1.45, py), (px - pr * 0.42, py - pr * 0.42),
            ]
            d.polygon(pts, fill=col)
        else:
            d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=col)


def render_tiktok_endcard(
    bg_media: Path,
    is_video_bg: bool,
    game_name: str,
    duration: float,
    out_mp4: Path,
    bg_offset: float = 0.0,
) -> None:
    """Render authentic animated TikTok Follow (+) + Heart (Like) + Save end-card over active gameplay."""
    frames = max(30, int(round(duration * FPS)))
    f_head = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 78)
    f_sub = font_sans_bold(38)
    f_rbx = font_sans_bold(52)
    f_lbl = font_sans_bold(28)
    f_url = font_sans_bold(58)

    # TikTok brand accents
    C_TT_PINK = (254, 44, 85)    # #FE2C55
    C_TT_CYAN = (37, 244, 238)   # #25F4EE

    # Animation cue timestamps (scale gracefully if duration is shorter than 3.2s)
    t_scale = min(1.0, max(0.70, duration / 3.5))
    t_follow_tap = 0.62 * t_scale
    t_like_tap = 1.42 * t_scale
    t_save_tap = 2.10 * t_scale

    if is_video_bg:
        bg_dur = max(1.0, probe_duration(bg_media))
        if bg_dur > duration + 0.5:
            seek_t = bg_offset % max(0.5, bg_dur - duration - 0.1)
            bg_in = ["-ss", f"{seek_t:.3f}", "-i", str(bg_media)]
            bg_trim = "setpts=PTS-STARTPTS,"
        else:
            bg_in = ["-stream_loop", "-1", "-i", str(bg_media)]
            bg_trim = f"trim=start={bg_offset % bg_dur:.3f}:duration={duration:.3f},setpts=PTS-STARTPTS,"
        bg_vf = (
            f"[0:v]{bg_trim}scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},eq=brightness=-0.16:contrast=1.06:saturation=1.08,fps={FPS}[bg]"
        )
    else:
        bg_in = ["-loop", "1", "-i", str(bg_media)]
        bg_vf = (
            f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},eq=brightness=-0.16,fps={FPS}[bg]"
        )

    cmd = [
        "ffmpeg", "-y",
        *bg_in,
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
        "-t", f"{duration:.3f}",
        "-filter_complex", f"{bg_vf};[bg][1:v]overlay=0:0:shortest=1[v]",
        "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-an", str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    # Pre-render static dark glass base card once for speed
    base_card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(base_card)
    bd.rectangle([0, 0, W, H], fill=(5, 8, 15, 95))
    bd.rounded_rectangle(
        [SAFE_LEFT + 10, 390, SAFE_RIGHT - 10, 1450],
        radius=48, fill=(9, 13, 22, 206), outline=(255, 255, 255, 52), width=3,
    )
    # Subtle inner divider below header
    bd.line([(SAFE_LEFT + 80, 588), (SAFE_RIGHT - 80, 588)], fill=(255, 255, 255, 34), width=2)

    try:
        for fi in range(frames):
            t = fi / FPS
            ov = base_card.copy()
            d = ImageDraw.Draw(ov)

            # 1) Header pop-in: FOLLOW + LIKE / DAILY ROBLOX CODES
            h_sc = _spring_scale(t, 0.0, 0.28)
            if h_sc > 0.05:
                pulse_y = int(math.sin(t * 6.0) * 3)
                _draw_outlined_text(
                    d, (SAFE_CX, 468 + pulse_y), "FOLLOW + LIKE",
                    f_head, C_GOLD + (255,), stroke_width=9,
                )
                _draw_outlined_text(
                    d, (SAFE_CX, 542 + pulse_y), "DAILY ROBLOX CODES",
                    f_sub, C_EMERALD + (255,), stroke_width=6,
                )

            # 2) TikTok Profile Circle (RBX) + Red '+' Follow Badge
            prof_cy = 695
            prof_sc = _spring_scale(t, 0.08, 0.28)
            if prof_sc > 0.05:
                # Subtle bump when '+' is tapped
                t_f = t - t_follow_tap
                tap_bump = 1.0 + (0.07 * math.sin(min(1.0, t_f / 0.22) * math.pi) if 0.0 <= t_f <= 0.22 else 0.0)
                r_prof = int(72 * prof_sc * tap_bump)
                # TikTok dual-tone offset glow (cyan left, pink right)
                d.ellipse(
                    [SAFE_CX - r_prof - 5, prof_cy - r_prof, SAFE_CX + r_prof - 5, prof_cy + r_prof],
                    outline=C_TT_CYAN + (160,), width=5,
                )
                d.ellipse(
                    [SAFE_CX - r_prof + 5, prof_cy - r_prof, SAFE_CX + r_prof + 5, prof_cy + r_prof],
                    outline=C_TT_PINK + (160,), width=5,
                )
                # Avatar body + crisp white border
                d.ellipse(
                    [SAFE_CX - r_prof, prof_cy - r_prof, SAFE_CX + r_prof, prof_cy + r_prof],
                    fill=C_SURFACE + (255,), outline=(255, 255, 255, 255), width=6,
                )
                _draw_outlined_text(d, (SAFE_CX, prof_cy + 2), "RBX", f_rbx, C_EMERALD + (255,), stroke_width=5)

                # Badge at bottom of avatar: red '+' -> tap ripple -> brief emerald '✓' -> shrinks away!
                badge_cy = prof_cy + r_prof
                if t < t_follow_tap:
                    # Gentle inviting pulse before tap
                    b_pulse = 1.0 + 0.08 * math.sin(t * 10.0)
                    br = int(27 * prof_sc * b_pulse)
                    d.ellipse(
                        [SAFE_CX - br, badge_cy - br, SAFE_CX + br, badge_cy + br],
                        fill=C_TT_PINK + (255,), outline=(255, 255, 255, 255), width=3,
                    )
                    _draw_plus(d, SAFE_CX, badge_cy, br * 0.50, (255, 255, 255, 255), thickness=max(4, int(br * 0.24)))
                else:
                    _draw_tap_ripple(d, SAFE_CX, badge_cy, t_f, dur=0.34, max_r=80.0, color_rgb=C_TT_PINK)
                    _draw_sparkle_burst(d, SAFE_CX, badge_cy, t_f, dur=0.45, max_r=78.0, count=6)
                    if t_f < 0.14:
                        # Quick squash of '+' before flipping to checkmark
                        u = t_f / 0.14
                        br = max(2, int(27 * (1.18 - 0.95 * u)))
                        d.ellipse(
                            [SAFE_CX - br, badge_cy - br, SAFE_CX + br, badge_cy + br],
                            fill=C_TT_PINK + (255,), outline=(255, 255, 255, 255), width=3,
                        )
                        _draw_plus(d, SAFE_CX, badge_cy, br * 0.45, (255, 255, 255, 255), thickness=max(3, int(br * 0.22)))
                    elif t_f < 0.58:
                        # Brief crisp white-on-emerald checkmark confirmation
                        u = min(1.0, (t_f - 0.14) / 0.16)
                        br = int(28 * (0.65 + 0.45 * math.sin(u * math.pi * 0.72)))
                        d.ellipse(
                            [SAFE_CX - br, badge_cy - br, SAFE_CX + br, badge_cy + br],
                            fill=C_EMERALD + (255,), outline=(255, 255, 255, 255), width=3,
                        )
                        _draw_checkmark(d, SAFE_CX, badge_cy, br * 0.95, (255, 255, 255, 255), width=max(4, int(br * 0.24)))
                    elif t_f < 0.78:
                        # Smoothly shrinks away completely (authentic TikTok '+' gone!)
                        u = (t_f - 0.58) / 0.20
                        br = int(26 * max(0.0, 1.0 - u ** 1.6))
                        if br > 3:
                            d.ellipse(
                                [SAFE_CX - br, badge_cy - br, SAFE_CX + br, badge_cy + br],
                                fill=C_EMERALD + (int(255 * (1.0 - u)),),
                            )
                            _draw_checkmark(d, SAFE_CX, badge_cy, br * 0.90, (255, 255, 255, int(255 * (1.0 - u))), width=max(3, int(br * 0.22)))

                # Follow status micro-label
                if t < t_follow_tap + 0.12:
                    _draw_outlined_text(d, (SAFE_CX, 822), "FOLLOW", f_lbl, C_TEXT + (235,), stroke_width=4)
                else:
                    _draw_outlined_text(d, (SAFE_CX, 822), "FOLLOWING", f_lbl, C_EMERALD + (255,), stroke_width=4)

            # 3) TikTok Heart (Like): White -> Tap Ripple -> Elastic Pop + Bright TikTok Red/Pink + Sparkle Burst
            heart_cy = 955
            heart_in = _spring_scale(t, 0.20, 0.30)
            if heart_in > 0.05:
                t_l = t - t_like_tap
                if t_l < 0.0:
                    # Unliked crisp white TikTok heart with gentle invite pulse
                    breathe = 1.0 + 0.035 * math.sin(t * 7.0)
                    hr = 58.0 * heart_in * breathe
                    # Subtle shadow
                    _draw_heart(d, SAFE_CX + 4, heart_cy + 6, hr, fill=(0, 0, 0, 120))
                    _draw_heart(d, SAFE_CX, heart_cy, hr, fill=(255, 255, 255, 245), outline=(226, 232, 240, 255), outline_width=4)
                    _draw_outlined_text(d, (SAFE_CX, 1042), "LIKE", f_lbl, C_TEXT + (235,), stroke_width=4)
                else:
                    # Elastic pop-fill into bright TikTok Red/Pink (#FE2C55)
                    if t_l < 0.42:
                        u = t_l / 0.42
                        pop = 1.0 + 0.36 * math.exp(-5.5 * u) * math.sin(u * math.pi * 2.1)
                    else:
                        pop = 1.0 + 0.045 * math.sin((t_l - 0.42) * 8.0)
                    hr = 62.0 * pop
                    # Soft pink glow behind heart
                    glow_r = int(hr * 1.38)
                    d.ellipse(
                        [SAFE_CX - glow_r, heart_cy - glow_r, SAFE_CX + glow_r, heart_cy + glow_r],
                        fill=C_TT_PINK + (52,),
                    )
                    _draw_tap_ripple(d, SAFE_CX, heart_cy, t_l, dur=0.36, max_r=112.0, color_rgb=C_TT_PINK)
                    _draw_sparkle_burst(d, SAFE_CX, heart_cy, t_l, dur=0.62, max_r=122.0, count=8)
                    # Shadow + filled TikTok pink/red heart
                    _draw_heart(d, SAFE_CX + 4, heart_cy + 6, hr, fill=(0, 0, 0, 140))
                    _draw_heart(d, SAFE_CX, heart_cy, hr, fill=C_TT_PINK + (255,), outline=(255, 255, 255, 220), outline_width=4)
                    _draw_outlined_text(d, (SAFE_CX, 1042), "LIKED!", f_lbl, C_TT_PINK + (255,), stroke_width=4)

            # 4) Bookmark / Save Accent Icon
            save_cy = 1145
            save_in = _spring_scale(t, 0.32, 0.28)
            if save_in > 0.05:
                t_s = t - t_save_tap
                if t_s < 0.0:
                    sr = 36.0 * save_in
                    _draw_bookmark(d, SAFE_CX + 3, save_cy + 5, sr, fill=(0, 0, 0, 110))
                    _draw_bookmark(d, SAFE_CX, save_cy, sr, fill=(255, 255, 255, 235), outline=(226, 232, 240, 255))
                    _draw_outlined_text(d, (SAFE_CX, 1206), "SAVE", f_lbl, C_MUTED + (245,), stroke_width=4)
                else:
                    pop_s = 1.0 + (0.24 * math.exp(-6.0 * (t_s / 0.35)) * math.sin((t_s / 0.35) * math.pi * 2.0) if t_s < 0.35 else 0.0)
                    sr = 38.0 * pop_s
                    _draw_tap_ripple(d, SAFE_CX, save_cy, t_s, dur=0.30, max_r=68.0, color_rgb=C_GOLD)
                    _draw_sparkle_burst(d, SAFE_CX, save_cy, t_s, dur=0.45, max_r=72.0, count=6, colors=(C_GOLD, (255, 255, 255)))
                    _draw_bookmark(d, SAFE_CX + 3, save_cy + 5, sr, fill=(0, 0, 0, 130))
                    _draw_bookmark(d, SAFE_CX, save_cy, sr, fill=C_GOLD + (255,), outline=(255, 255, 255, 220))
                    _draw_outlined_text(d, (SAFE_CX, 1206), "SAVED!", f_lbl, C_GOLD + (255,), stroke_width=4)

            # 5) Bottom Website CTA Pill: rbxcodes.online
            url_sc = _spring_scale(t, 0.14, 0.26)
            if url_sc > 0.15:
                u_pulse = 1.0 + 0.022 * math.sin(t * 7.5)
                sc = url_sc * u_pulse
                pw = int((SAFE_W - 150) * sc)
                ph = int(108 * sc)
                py = 1338
                d.rounded_rectangle(
                    [SAFE_CX - pw // 2 + 5, py - ph // 2 + 7, SAFE_CX + pw // 2 + 5, py + ph // 2 + 7],
                    radius=34, fill=(0, 0, 0, 180),
                )
                d.rounded_rectangle(
                    [SAFE_CX - pw // 2, py - ph // 2, SAFE_CX + pw // 2, py + ph // 2],
                    radius=34, fill=C_CYAN + (255,), outline=(255, 255, 255, 210), width=4,
                )
                if url_sc >= 0.72:
                    d.text((SAFE_CX, py), "rbxcodes.online", font=f_url, fill=C_BG + (255,), anchor="mm")

            proc.stdin.write(ov.tobytes())
    finally:
        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"render_tiktok_endcard ffmpeg failed with code {ret}")


def render_like_subscribe_outro(
    bg_media: Path,
    is_video_bg: bool,
    game_name: str,
    duration: float,
    out_mp4: Path,
    bg_offset: float = 0.0,
) -> None:
    """Render bold animated LIKE & SUBSCRIBE outro (pop-in + bounce + pulse) over active gameplay."""
    frames = max(30, int(round(duration * FPS)))
    f_big = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 84)
    f_sub = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 54)
    f_btn = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 66)
    f_pill = font_sans_bold(32)
    f_url = font_sans_bold(36)

    # Start ffmpeg taking bg_media (input 0) and raw RGBA overlay stream on stdin (input 1)
    if is_video_bg:
        bg_dur = max(1.0, probe_duration(bg_media))
        if bg_dur > duration + 0.5:
            seek_t = bg_offset % max(0.5, bg_dur - duration - 0.1)
            bg_in = ["-ss", f"{seek_t:.3f}", "-i", str(bg_media)]
            bg_trim = "setpts=PTS-STARTPTS,"
        else:
            bg_in = ["-stream_loop", "-1", "-i", str(bg_media)]
            bg_trim = f"trim=start={bg_offset % bg_dur:.3f}:duration={duration:.3f},setpts=PTS-STARTPTS,"
        bg_vf = f"[0:v]{bg_trim}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},eq=brightness=-0.15:contrast=1.06:saturation=1.08,fps={FPS}[bg]"
    else:
        bg_in = ["-loop", "1", "-i", str(bg_media)]
        bg_vf = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},eq=brightness=-0.15,fps={FPS}[bg]"

    cmd = [
        "ffmpeg", "-y",
        *bg_in,
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
        "-t", f"{duration:.3f}",
        "-filter_complex", f"{bg_vf};[bg][1:v]overlay=0:0:shortest=1[v]",
        "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-an", str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    try:
        for fi in range(frames):
            t = fi / FPS
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)

            # Dark subtle center vignette card for maximum readability
            d.rounded_rectangle(
                [SAFE_LEFT, 430, SAFE_RIGHT, 1430],
                radius=40, fill=(9, 13, 22, 190), outline=(255, 255, 255, 45), width=3
            )

            # Top badge: rbxcodes.online
            d.rounded_rectangle(
                [SAFE_CX - 330, 260, SAFE_CX + 330, 340],
                radius=40, fill=(15, 22, 38, 235), outline=(74, 222, 128, 220), width=4
            )
            d.text((SAFE_CX, 300), "rbxcodes.online  •  LINK IN COMMENTS", font=f_pill, fill=C_EMERALD + (255,), anchor="mm")

            # Headline pop-in + gentle pulse
            h_sc = _spring_scale(t, 0.0, 0.28)
            if h_sc > 0.05:
                pulse_y = int(math.sin(t * 7.5) * 6)
                _draw_outlined_text(d, (SAFE_CX, 545 + pulse_y), "LIKE & SUBSCRIBE", f_big, (250, 204, 21, 255), stroke_width=10)
                _draw_outlined_text(d, (SAFE_CX, 635 + pulse_y), "FOR MORE CODES!", f_sub, (74, 222, 128, 255), stroke_width=8)

            # Button 1: BOLD YELLOW/WHITE LIKE BUTTON
            like_sc = _spring_scale(t, 0.12, 0.30)
            if like_sc > 0.05:
                like_pulse = 1.0 + 0.045 * math.sin(t * 9.0)
                sc = like_sc * like_pulse
                bw, bh = int(680 * sc), int(156 * sc)
                cy = 845
                # Thick black drop shadow
                d.rounded_rectangle(
                    [SAFE_CX - bw//2 + 8, cy - bh//2 + 12, SAFE_CX + bw//2 + 8, cy + bh//2 + 12],
                    radius=34, fill=(0, 0, 0, 220)
                )
                # Button fill (bright gold-yellow) + thick black border
                d.rounded_rectangle(
                    [SAFE_CX - bw//2, cy - bh//2, SAFE_CX + bw//2, cy + bh//2],
                    radius=34, fill=(250, 204, 21, 255), outline=(0, 0, 0, 255), width=10
                )
                # Top glossy highlight
                d.rounded_rectangle(
                    [SAFE_CX - bw//2 + 18, cy - bh//2 + 12, SAFE_CX + bw//2 - 18, cy - bh//2 + 34],
                    radius=12, fill=(255, 255, 255, 110)
                )
                _draw_thumbs_up(d, SAFE_CX - int(150 * sc), cy, int(56 * sc), (255, 255, 255, 255))
                _draw_outlined_text(d, (SAFE_CX + int(45 * sc), cy + 4), "LIKE", f_btn, (255, 255, 255, 255), stroke_width=9)

            # Button 2: HUGE RED SUBSCRIBE BUTTON
            sub_sc = _spring_scale(t, 0.28, 0.32)
            if sub_sc > 0.05:
                sub_pulse = 1.0 + 0.055 * math.sin(t * 10.5 + 1.2)
                sc = sub_sc * sub_pulse
                bw, bh = int(740 * sc), int(172 * sc)
                cy = 1075
                # Thick black drop shadow
                d.rounded_rectangle(
                    [SAFE_CX - bw//2 + 10, cy - bh//2 + 14, SAFE_CX + bw//2 + 10, cy + bh//2 + 14],
                    radius=36, fill=(0, 0, 0, 230)
                )
                # Bright YouTube red + pulsing glow border
                glow = int(180 + 75 * math.sin(t * 12.0))
                d.rounded_rectangle(
                    [SAFE_CX - bw//2 - 6, cy - bh//2 - 6, SAFE_CX + bw//2 + 6, cy + bh//2 + 6],
                    radius=40, outline=(255, 255, 255, glow), width=6
                )
                d.rounded_rectangle(
                    [SAFE_CX - bw//2, cy - bh//2, SAFE_CX + bw//2, cy + bh//2],
                    radius=36, fill=(239, 35, 35, 255), outline=(0, 0, 0, 255), width=10
                )
                d.rounded_rectangle(
                    [SAFE_CX - bw//2 + 20, cy - bh//2 + 12, SAFE_CX + bw//2 - 20, cy - bh//2 + 36],
                    radius=12, fill=(255, 255, 255, 90)
                )
                _draw_play_icon(d, SAFE_CX - int(225 * sc), cy, int(52 * sc), (255, 255, 255, 255))
                _draw_outlined_text(d, (SAFE_CX + int(40 * sc), cy + 5), "SUBSCRIBE", f_btn, (255, 255, 255, 255), stroke_width=9)

            # Animated sparkle stars around buttons
            for k_idx, (sx, sy, ph) in enumerate([
                (SAFE_LEFT + 70, 770, 0.0), (SAFE_RIGHT - 70, 810, 1.4),
                (SAFE_LEFT + 60, 1140, 2.5), (SAFE_RIGHT - 65, 1120, 3.8),
            ]):
                r = int(14 + 10 * abs(math.sin(t * 6.5 + ph)))
                col = (250, 204, 21, 240) if k_idx % 2 == 0 else (255, 255, 255, 230)
                pts = [
                    (sx, sy - r), (sx + r//3, sy - r//3), (sx + r, sy),
                    (sx + r//3, sy + r//3), (sx, sy + r), (sx - r//3, sy + r//3),
                    (sx - r, sy), (sx - r//3, sy - r//3),
                ]
                d.polygon(pts, fill=col, outline=(0, 0, 0, 255))

            # Bottom reminder line
            d.text((SAFE_CX, 1300), f"DAILY WORKING {game_name.upper()} CODES", font=f_url, fill=C_TEXT + (255,), anchor="mm")
            d.text((SAFE_CX, 1358), "rbxcodes.online  •  1-Click Copy", font=f_pill, fill=C_CYAN + (255,), anchor="mm")

            proc.stdin.write(ov.tobytes())
    finally:
        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"render_like_subscribe_outro ffmpeg failed with code {ret}")


def make_thumbnail(
    game_name: str,
    code_count: int,
    best_code: str,
    bg_source: Path | None,
    is_video_bg: bool,
    out_jpg: Path,
) -> None:
    """Blueqlow-style 1280x720 thumbnail: bold green-yellow '{N} NEW CODES' + redeem box left, bright gameplay right."""
    TW, TH = 1280, 720
    canvas = Image.new("RGB", (TW, TH), C_BG)

    # Extract bright gameplay frame for right/full background
    frame_img = None
    if bg_source and bg_source.exists():
        if is_video_bg:
            tmp_f = out_jpg.with_suffix(".frame.jpg")
            subprocess.run([
                "ffmpeg", "-y", "-ss", "4.0", "-i", str(bg_source), "-vframes", "1", str(tmp_f)
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if tmp_f.exists():
                frame_img = Image.open(tmp_f).convert("RGB")
                tmp_f.unlink(missing_ok=True)
        else:
            frame_img = Image.open(bg_source).convert("RGB")

    if frame_img is not None:
        # Boost brightness/saturation slightly for clickable YouTube pop
        frame_img = ImageEnhance.Brightness(frame_img).enhance(1.12)
        frame_img = ImageEnhance.Contrast(frame_img).enhance(1.10)
        frame_img = ImageEnhance.Color(frame_img).enhance(1.18)
        bg_fit = ImageOps.fit(frame_img, (TW, TH), method=Image.Resampling.LANCZOS)
        canvas.paste(bg_fit, (0, 0))

    # Left dark-to-transparent gradient so left text pops cleanly while right stays bright action
    grad = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for x in range(int(TW * 0.68)):
        alpha = int(235 * (1.0 - (x / (TW * 0.68)) ** 1.4))
        gd.line([(x, 0), (x, TH)], fill=(9, 13, 22, alpha))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), grad).convert("RGB")
    d = ImageDraw.Draw(canvas)

    f_num = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 156)
    f_hdr = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 94)
    f_game = load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 54)
    f_box = font_mono_bold(42)
    f_btn = font_sans_bold(34)

    # Game tag pill top-left
    d.rounded_rectangle([48, 40, 560, 108], radius=24, fill=(15, 22, 38), outline=C_EMERALD, width=5)
    d.text((304, 74), f"{game_name.upper()} • WORKING", font=f_btn, fill=C_TEXT, anchor="mm")

    # Bold green-yellow headline with thick black outline
    _draw_outlined_text(d, (54, 210), f"{code_count} NEW", f_num, (250, 204, 21), stroke_fill=(0, 0, 0), stroke_width=14, anchor="lm")
    _draw_outlined_text(d, (54, 345), "CODES!", f_hdr, (74, 222, 128), stroke_fill=(0, 0, 0), stroke_width=12, anchor="lm")

    # Code Redeem Box bottom-left
    d.rounded_rectangle([48, 445, 650, 655], radius=28, fill=(15, 22, 38), outline=(255, 255, 255), width=6)
    d.text((78, 480), "ENTER CODE", font=font_sans_bold(24), fill=C_MUTED, anchor="lm")
    d.rounded_rectangle([74, 510, 440, 608], radius=16, fill=(9, 13, 22), outline=C_GOLD, width=4)
    d.text((257, 559), best_code[:12], font=f_box, fill=C_GOLD, anchor="mm")
    d.rounded_rectangle([456, 510, 626, 608], radius=16, fill=C_EMERALD, outline=(0, 0, 0), width=4)
    d.text((541, 559), "REDEEM", font=f_btn, fill=(9, 13, 22), anchor="mm")

    canvas.save(out_jpg, quality=92, optimize=True)


def make_metadata(game: dict, featured_codes: list[dict], top_reward: str, month_year: str) -> dict:
    name = game["name"]
    slug = game["slug"]
    url = f"{SITE}/codes/{canonical_slug(slug, name)}"
    game_tag = "#" + re.sub(r"[^a-z0-9]", "", slug.lower() or name.lower())
    game_upper = name.upper()
    parts = month_year.split()
    month_upper = parts[0].upper() if parts else "DECEMBER"
    year_str = parts[1] if len(parts) > 1 else str(dt.date.today().year)

    # Blueqlow-style high-CTR SEO title (strictly <= 100 chars)
    title = f"*NEW* ALL WORKING CODES FOR {game_upper} IN {month_upper} {year_str}! ROBLOX {game_upper} CODES"
    if len(title) > 100:
        title = f"*NEW* ALL WORKING CODES FOR {game_upper} IN {month_upper} {year_str}! ROBLOX CODES"
    if len(title) > 100:
        title = f"*NEW* ALL WORKING {game_upper} CODES ({month_upper} {year_str})!"[:100]

    code_lines = []
    for c in featured_codes:
        rew = f" — {c['reward']}" if c.get("reward") else ""
        code_lines.append(f"• {c['code']}{rew}")

    desc = (
        f"{title}\n\n"
        f"⭐ All live codes & 1-click copy: {url}\n"
        f"⭐ Subscribe for daily Roblox codes!\n\n"
        f"Working {name} codes ({month_year}):\n"
        + "\n".join(code_lines)
        + f'\n\n💬 Comment "{name}" if these worked!\n\n'
        f"About Roblox {name} Codes:\n"
        f"Roblox is an online multiplayer gaming platform where players explore millions of community-created experiences. "
        f"We track and verify new {name} update codes every day on rbxcodes.online so you never miss free rewards, boosts, or items.\n\n"
        f"#roblox #robloxcodes {game_tag} #shorts"
    )

    best = featured_codes[0]
    best_rew = best.get("reward") or "Free Rewards"
    pinned = (
        f"⭐ Best code: {best['code']} ({best_rew})\n"
        f"🔗 All working {name} codes (1-click copy): {url}?utm_source=youtube&utm_medium=shorts&utm_campaign={slug}_codes\n"
        f'💬 Comment "{name}" if these worked!'
    )

    return {
        "game": slug,
        "name": name,
        "best_code": best["code"],
        "best_reward": best_rew,
        "pinned_comment": pinned,
        "short": {
            "title": title,
            "description": desc,
            "tags": [
                "Roblox",
                f"Roblox {name}",
                f"{name} codes",
                f"roblox {name} codes",
                f"{name} codes {month_year.lower()}",
                f"all working codes for {name}",
                "roblox codes",
                "roblox shorts",
            ],
            "category_id": "20",
        },
    }

def main() -> None:
    ap = argparse.ArgumentParser(description="Rebuilt v10 YouTube Short generator")
    ap.add_argument("--out-dir", default=str(TT_HERE / "out"))
    ap.add_argument("--game-slug", default="")
    ap.add_argument("--slot", type=int, default=0)
    ap.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    ap.add_argument("--bg-video", default=None, help="Optional real gameplay MP4 background override")
    ap.add_argument("--worker-js", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg = load_cfg()
    cooldown_days = int(cfg.get("rate_limit", {}).get("cooldown_days", 7))
    max_featured = int(cfg.get("shorts", {}).get("max_codes_featured", 3))
    min_active = int(cfg.get("qa", {}).get("min_active_codes", 2))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    games = load_merged_games(args.worker_js or None)
    # Filter to games with >= min_active good codes
    eligible = []
    for g in games:
        good = filter_good_codes(g.get("codes", []))
        if len(good) >= min_active:
            g["codes"] = good
            eligible.append(g)

    # Rank by live concurrent players (trending first)
    with_uid = [g for g in eligible if g.get("universeId")]
    if with_uid:
        players = rbxdata.live_players([int(g["universeId"]) for g in with_uid])
        for g in eligible:
            uid = g.get("universeId")
            g["playing"] = players.get(int(uid), 0) if uid else 0
    else:
        for g in eligible:
            g["playing"] = 0

    eligible.sort(key=lambda g: (-g.get("playing", 0), -len(g["codes"]), g["name"].lower()))
    top_limit = int(cfg.get("rate_limit", {}).get("top_games_limit", 28))
    top_eligible = eligible[:top_limit] if top_limit > 0 else eligible

    blocked = recent_cooldown_slugs(Path(args.state_file), cooldown_days=cooldown_days)
    selected = None
    if args.game_slug:
        selected = next((g for g in eligible if g["slug"] == args.game_slug.strip()), None)
        if not selected:
            raise SystemExit(f"Requested game slug '{args.game_slug}' not found or has < {min_active} active codes.")
    else:
        pool = [g for g in top_eligible if g["slug"] not in blocked]
        if not pool:
            pool = top_eligible
        # Prefer games that have at least one explicit reward
        rich_pool = [g for g in pool if any(c.get("reward") for c in g["codes"][:4])]
        pick_pool = rich_pool if rich_pool else pool
        idx = min(max(0, args.slot), len(pick_pool) - 1)
        selected = pick_pool[idx]

    featured = selected["codes"][:max_featured]
    top_reward = extract_top_reward(featured)
    now = dt.datetime.now(dt.timezone.utc)
    month_year = now.strftime("%B %Y")

    print(
        f"[v10] Selected: {selected['name']} ({selected['slug']}) | "
        f"playing={selected.get('playing', 0):,} | active={len(selected['codes'])} | "
        f"featured={len(featured)} | topReward={top_reward}"
    )

    # Download official Roblox media into a per-game folder (trailer video + HD screenshots + icon)
    media_dir = work_dir / "media" / selected["slug"]
    media = {"screenshots": [], "preview_video": None, "icon": None}
    uid_int = int(selected["universeId"]) if selected.get("universeId") else None
    if uid_int:
        media = rbxdata.download_images(uid_int, media_dir)
    raw_shots = media.get("screenshots") or media.get("shots") or []
    print(f"[v10] Media ({selected['slug']}, uid={uid_int}): preview_video={bool(media.get('preview_video'))}, shots={len(raw_shots)}, icon={bool(media.get('icon'))}")

    icon_path = Path(media["icon"]) if media.get("icon") else None
    gameplay_vid = resolve_gameplay_video(selected["slug"], args.bg_video)
    cand_vid = Path(media["preview_video"]) if media.get("preview_video") else None
    preview_vid = gameplay_vid or (cand_vid if is_valid_video(cand_vid) else None)
    shots = [Path(s) for s in raw_shots if Path(s).exists()]
    if not shots and uid_int:
        shots = fetch_roblox_thumbnails_fallback(uid_int, media_dir)
        print(f"[v10] Fallback thumbnails fetched ({selected['slug']}): {len(shots)}")

    if gameplay_vid:
        bg_kind = "override_clip" if (args.bg_video and Path(args.bg_video).resolve() == gameplay_vid.resolve()) else "local_game_clip"
        bg_source_str = str(gameplay_vid.relative_to(REPO)) if str(gameplay_vid).startswith(str(REPO)) else gameplay_vid.name
        print(f"[v10] Using game-matched Roblox gameplay background: {bg_source_str}")
    elif preview_vid:
        bg_kind = "roblox_preview_video"
        bg_source_str = f"media/{selected['slug']}/{preview_vid.name}"
        print(f"[v10] Using official Roblox GamePreviewVideo for {selected['name']}: {bg_source_str}")
    elif shots:
        bg_kind = "roblox_screenshots_ken_burns"
        bg_source_str = f"roblox_screenshots_ken_burns:{selected['slug']}:{uid_int}"
        print(f"[v10] Using official Roblox artwork + Ken Burns for {selected['slug']} ({len(shots)} shots)")
    elif icon_path:
        bg_kind = "roblox_icon_ken_burns"
        bg_source_str = f"roblox_icon_ken_burns:{selected['slug']}:{uid_int}"
        print(f"[v10] Using official Roblox icon + Ken Burns for {selected['slug']}")
    else:
        bg_kind = "branded_neutral_fallback"
        bg_source_str = f"branded_neutral_fallback:{selected['slug']}"
        print(f"[v10] Using neutral branded background for {selected['slug']}")

    asset_binding = asset_guard.build_asset_binding(
        game_slug=selected["slug"],
        game_name=selected["name"],
        universe_id=uid_int,
        bg_kind=bg_kind,
        bg_source=bg_source_str,
        shots_count=len(shots),
    )

    if args.dry_run:
        meta = make_metadata(selected, featured, top_reward, month_year)
        meta["universe_id"] = uid_int
        meta["bg_source"] = bg_source_str
        meta["asset_binding"] = asset_binding
        guard_msg = asset_guard.assert_asset_game_binding(meta, expected_slug=selected["slug"], expected_universe_id=uid_int)
        (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"[v10] Dry-run asset guard PASS: {guard_msg}")
        print("[v10] Dry run complete. Title:", meta["short"]["title"])
        return

    # Prepare dynamic background images for Ken Burns fallback
    bg_imgs: list[Path] = []
    if shots:
        for i, s in enumerate(shots[:4]):
            dst = work_dir / f"bg_{i}.jpg"
            prepare_bg_image(s, dst)
            bg_imgs.append(dst)
    if not bg_imgs:
        dst = work_dir / "bg_0.jpg"
        prepare_bg_image(icon_path, dst)
        bg_imgs.append(dst)

    # Generate Voiceover clips (Hook + top 2-3 Codes + Outro)
    hook_rew_spoken = top_reward.lower() if "code" not in top_reward.lower() else "free rewards"
    hook_script = f"New {selected['name']} codes! Grab {hook_rew_spoken} free right now."

    ordinals = ["Code one", "Code two", "Code three", "Code four"]
    code_scripts = []
    for i, c in enumerate(featured):
        spoken_code = voice_mod.speak_code(c["code"])
        rew = (c.get("reward") or "free rewards").rstrip(".")
        code_scripts.append(f"{ordinals[i]}: {spoken_code}, for {rew}.")

    cta_script = f"Get all working {selected['name']} codes at R B X codes dot online!"
    sub_script = "Follow, like, and save for daily Roblox codes on R B X codes dot online!"

    all_scripts = (
        [("hook", hook_script)]
        + [(f"code_{i+1}", s) for i, s in enumerate(code_scripts)]
        + [("cta", cta_script), ("subscribe", sub_script)]
    )
    voice_files: list[tuple[str, Path, float]] = []
    for label, text in all_scripts:
        vp = work_dir / f"vo_{label}.wav"
        voice_mod.synthesize(text, vp, brand_mode="spoken")
        dur = probe_duration(vp)
        voice_files.append((label, vp, dur))

    print(f"[v10] Voice engine used: {voice_mod.ENGINE_USED.get('name')}")
    for label, _, d in voice_files:
        print(f"  - {label}: {d:.2f}s")

    # Build timeline keeping total duration strictly within 15-25 seconds
    seg_specs: list[tuple[str, Path, float, float]] = []  # (label, vo_path, seg_dur, vo_offset)
    for label, vp, vdur in voice_files:
        if label == "subscribe":
            seg_specs.append((label, vp, vdur + 0.10 + 1.0, 0.10))  # +1.0s clean tail
        elif label == "cta":
            seg_specs.append((label, vp, max(2.4, vdur + 0.30), 0.12))
        else:
            pad = 0.38 if label.startswith("code_") else 0.45
            seg_specs.append((label, vp, max(2.2, vdur + pad), 0.14))

    total_dur = sum(s[2] for s in seg_specs)
    if total_dur < 15.2:
        extra = (15.5 - total_dur) / len(seg_specs)
        seg_specs = [(l, vp, d + extra, off) for (l, vp, d, off) in seg_specs]
        total_dur = sum(s[2] for s in seg_specs)
    elif total_dur > 34.0:
        # Trim padding first so we never clip speech
        scale = 33.5 / total_dur
        seg_specs = [(l, vp, max(probe_duration(vp) + 0.12, d * scale), 0.08) for (l, vp, d, off) in seg_specs]
        total_dur = sum(s[2] for s in seg_specs)

    # Render overlays & video segments
    seg_mp4s: list[Path] = []
    voice_timeline: list[tuple[Path, float]] = []
    sfx_timeline: list[tuple[Path, float]] = []
    t_cursor = 0.0

    for i, (label, vp, seg_dur, vo_off) in enumerate(seg_specs):
        ov_png = work_dir / f"ov_{label}.png"
        if label == "hook":
            make_hook_overlay(selected["name"], top_reward, len(selected["codes"]), selected.get("playing", 0), icon_path, month_year, ov_png)
            if WHOOSH_SFX.exists():
                sfx_timeline.append((WHOOSH_SFX, 0.02))
        elif label.startswith("code_"):
            c_idx = int(label.split("_")[1])
            c_obj = featured[c_idx - 1]
            make_code_overlay(
                selected["name"], selected.get("playing", 0), icon_path,
                c_obj["code"], c_obj.get("reward", ""), c_idx, len(featured), ov_png
            )
            if POP_SFX.exists():
                sfx_timeline.append((POP_SFX, t_cursor + 0.04))
        elif label == "cta":
            make_outro_overlay(selected["name"], len(selected["codes"]), selected.get("playing", 0), icon_path, ov_png)
            if WHOOSH_SFX.exists():
                sfx_timeline.append((WHOOSH_SFX, t_cursor + 0.04))
        else:
            if POP_SFX.exists():
                t_sc = min(1.0, max(0.70, seg_dur / 3.5))
                sfx_timeline.append((POP_SFX, t_cursor + 0.62 * t_sc))
                sfx_timeline.append((POP_SFX, t_cursor + 1.42 * t_sc))

        voice_timeline.append((vp, t_cursor + vo_off))

        seg_mp4 = work_dir / f"seg_{i:02d}_{label}.mp4"
        use_vid = bool(preview_vid and preview_vid.exists())
        bg_src = preview_vid if use_vid else bg_imgs[i % len(bg_imgs)]
        if label == "subscribe":
            render_tiktok_endcard(bg_src, use_vid, selected["name"], seg_dur, seg_mp4, bg_offset=t_cursor)
        else:
            render_segment(bg_src, use_vid, ov_png, seg_dur, i, seg_mp4, bg_offset=t_cursor)
        seg_mp4s.append(seg_mp4)
        t_cursor += seg_dur

    # Concatenate video segments
    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_mp4s) + "\n", encoding="utf-8")
    video_only = work_dir / "video_only.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c", "copy", str(video_only)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # Mix audio
    audio_wav = work_dir / "audio_mix.wav"
    build_audio_mix(voice_timeline, sfx_timeline, total_dur, audio_wav)

    # Mux final Short
    final_mp4 = out_dir / "short.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-i", str(video_only), "-i", str(audio_wav),
        "-c:v", "copy", "-af", f"afade=t=out:st={max(0.0, total_dur - 0.8):.3f}:d=0.8", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", "-shortest", str(final_mp4)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # Generate high-CTR 1280x720 thumbnail via thumbnail.py (official HD Roblox artwork + censored redeem box)
    thumb_jpg = out_dir / "thumbnail.jpg"
    try:
        import thumbnail as thumb_mod  # noqa: E402
        thumb_mod.generate_thumbnail(
            game_name=selected["name"],
            out_jpg=thumb_jpg,
            universe_id=int(selected["universeId"]),
            bg_image=(bg_imgs[0] if bg_imgs else None),
            best_code=featured[0]["code"],
        )
    except Exception as _te:
        print(f"[v10] thumbnail.py fallback warning: {_te}")
        thumb_bg = preview_vid if (preview_vid and preview_vid.exists()) else (bg_imgs[0] if bg_imgs else None)
        make_thumbnail(selected["name"], len(selected["codes"]), featured[0]["code"], thumb_bg, bool(preview_vid and preview_vid.exists()), thumb_jpg)

    meta = make_metadata(selected, featured, top_reward, month_year)
    meta["script"] = {label: text for label, text in all_scripts}
    meta["featured_codes"] = featured
    meta["duration_sec"] = round(probe_duration(final_mp4), 2)
    meta["voice_engine"] = voice_mod.ENGINE_USED.get("name")
    meta["universe_id"] = uid_int
    meta["bg_source"] = bg_source_str
    meta["asset_binding"] = asset_binding
    guard_msg = asset_guard.assert_asset_game_binding(meta, expected_slug=selected["slug"], expected_universe_id=uid_int)
    print(f"[v10] Asset guard PASS: {guard_msg}")
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    print(f"[v10] Rendered {final_mp4} ({meta['duration_sec']}s, {final_mp4.stat().st_size / 1024:.0f} KB)")
    print(f"[v10] Title: {meta['short']['title']}")


if __name__ == "__main__":
    main()
