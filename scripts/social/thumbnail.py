#!/usr/bin/env python3
"""High-CTR 1280x720 YouTube Thumbnail Generator for @RobloxCodesDaily.

Style:
- Right / full bleed: Official highest-resolution Roblox game artwork
  (1024x576 via Roblox Media v2 + assetdelivery, fallback 768x432 Thumbnails API),
  upscaled with LANCZOS + subtle sharpening and vibrant color pop.
- Left (strict 56px safe margin — nothing ever clipped):
  - Line 1: "ALL NEW" in chunky neon-green display font with thick black outline + 3D shadow.
  - Line 2: "CODES {YEAR}" in chunky red-orange display font with thick black outline + 3D shadow.
  - Stylized Roblox Code Redeem Box: yellow CODE badge left, heavily censored/blurred
    unreadable code center, bright yellow REDEEM button right.
  - Smooth curved red arrow with black outline pointing up-right at REDEEM.
  - Clean subtle game name badge bottom-left.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import io
import json
import math
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
FONTS_DIR = HERE / "fonts"
UA = "Mozilla/5.0 (rbxcodes-youtube-pipeline; +https://rbxcodes.online)"

TW, TH = 1280, 720
SAFE_X = 58


def _http_get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        if len(raw) >= 2 and raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return raw


def _http_json(url: str, timeout: int = 20):
    return json.loads(_http_get(url, timeout=timeout).decode("utf-8"))


def fetch_best_roblox_artwork(
    universe_id: int,
    cache_dir: Path | None = None,
    prefer_index: int = 0,
) -> Image.Image | None:
    """Fetch the highest-resolution official Roblox game thumbnail/artwork for a universe.

    Priority:
    1. Official Roblox v2 Media API + assetdelivery (native 1024x576 lossless PNG).
    2. Official Roblox Thumbnails API (768x432 PNG).
    3. Official Roblox Game Icon API (512x512 PNG) as last resort.
    """
    candidates: list[tuple[int, Image.Image]] = []

    # 1) Roblox Media v2 -> assetdelivery (1024x576)
    try:
        media = _http_json(f"https://games.roblox.com/v2/games/{universe_id}/media", timeout=20)
        img_ids = [
            item["imageId"]
            for item in (media.get("data") or [])
            if item.get("assetType") == "Image"
            and item.get("imageId")
            and item.get("approved", True)
        ]
        # Fetch up to 3 images so we can pick the highest-res landscape artwork
        for idx, img_id in enumerate(img_ids[:3]):
            try:
                ad = _http_json(
                    f"https://assetdelivery.roblox.com/v2/assetId/{img_id}",
                    timeout=18,
                )
                locs = ad.get("locations") or []
                if not locs or not locs[0].get("location"):
                    continue
                raw = _http_get(str(locs[0]["location"]), timeout=25)
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                if im.width >= 640 and im.width >= im.height:
                    candidates.append((im.width * im.height, im))
                    if idx == prefer_index and im.width >= 1024:
                        break
            except Exception:
                continue
    except Exception as e:
        print(f"[thumbnail] Roblox media v2 warning for {universe_id}: {e}")

    # 2) Fallback: Thumbnails multiget API (768x432)
    if not candidates:
        try:
            url = (
                "https://thumbnails.roblox.com/v1/games/multiget/thumbnails"
                f"?universeIds={universe_id}&countPerUniverse=5&defaults=true"
                "&size=768x432&format=Png&isCircular=false"
            )
            data = _http_json(url, timeout=20)
            thumbs = (data.get("data") or [{}])[0].get("thumbnails") or []
            for t in thumbs[:3]:
                if t.get("state") == "Completed" and t.get("imageUrl"):
                    raw = _http_get(str(t["imageUrl"]), timeout=25)
                    im = Image.open(io.BytesIO(raw)).convert("RGB")
                    candidates.append((im.width * im.height, im))
                    break
        except Exception as e:
            print(f"[thumbnail] Roblox thumbnails API warning for {universe_id}: {e}")

    # 3) Last resort: 512x512 icon
    if not candidates:
        try:
            url = (
                "https://thumbnails.roblox.com/v1/games/icons"
                f"?universeIds={universe_id}&size=512x512&format=Png&isCircular=false"
            )
            data = _http_json(url, timeout=15)
            item = (data.get("data") or [{}])[0]
            if item.get("imageUrl"):
                raw = _http_get(str(item["imageUrl"]), timeout=20)
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                candidates.append((im.width * im.height, im))
        except Exception as e:
            print(f"[thumbnail] Roblox icons API warning for {universe_id}: {e}")

    if not candidates:
        return None

    # Pick preferred index if available, else largest pixel count
    if 0 <= prefer_index < len(candidates):
        chosen = candidates[prefer_index][1]
    else:
        candidates.sort(key=lambda x: -x[0])
        chosen = candidates[0][1]

    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        chosen.save(cache_dir / f"roblox_hd_{universe_id}.png")
    return chosen


def _load_font(candidates: list[str], size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    for name in candidates:
        p = FONTS_DIR / name
        if p.exists():
            try:
                f = ImageFont.truetype(str(p), size)
                if weight is not None:
                    try:
                        f.set_variation_by_axes([weight])
                    except Exception:
                        pass
                return f
            except Exception:
                continue
    for fallback in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(fallback).exists():
            return ImageFont.truetype(fallback, size)
    return ImageFont.load_default()


def _make_vertical_gradient(w: int, h: int, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> Image.Image:
    grad = Image.new("RGBA", (w, h))
    px = grad.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        r = int(top_rgb[0] * (1 - t) + bot_rgb[0] * t)
        g = int(top_rgb[1] * (1 - t) + bot_rgb[1] * t)
        b = int(top_rgb[2] * (1 - t) + bot_rgb[2] * t)
        for x in range(w):
            px[x, y] = (r, g, b, 255)
    return grad


def _draw_styled_headline(
    base: Image.Image,
    text: str,
    x: int,
    y: int,
    font: ImageFont.FreeTypeFont,
    top_rgb: tuple[int, int, int],
    bot_rgb: tuple[int, int, int],
    stroke_width: int = 14,
    shadow_offset: tuple[int, int] = (7, 10),
    shear: float = -0.07,
) -> tuple[int, int, int, int]:
    """Render bold slightly-slanted headline with vertical gradient fill, thick black stroke, and 3D drop shadow."""
    pad = stroke_width + 36
    tmp_d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bbox = tmp_d.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    cw = tw + pad * 2 + 40
    ch = th + pad * 2 + 20

    ox = pad - bbox[0] + 16
    oy = pad - bbox[1]

    # 1) Soft + hard drop shadow layer
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.text(
        (ox + shadow_offset[0], oy + shadow_offset[1]),
        text,
        font=font,
        fill=(0, 0, 0, 235),
        stroke_width=stroke_width + 2,
        stroke_fill=(0, 0, 0, 235),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=4))

    # 2) Crisp black stroke layer
    outline = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    od = ImageDraw.Draw(outline)
    od.text(
        (ox, oy),
        text,
        font=font,
        fill=(0, 0, 0, 255),
        stroke_width=stroke_width,
        stroke_fill=(0, 0, 0, 255),
    )

    # 3) Gradient fill mask (pure glyph interior)
    fill_mask = Image.new("L", (cw, ch), 0)
    md = ImageDraw.Draw(fill_mask)
    md.text((ox, oy), text, font=font, fill=255)

    grad_full = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    grad_patch = _make_vertical_gradient(cw, max(th, 1), top_rgb, bot_rgb)
    grad_full.paste(grad_patch, (0, pad))
    fill_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    fill_layer.paste(grad_full, (0, 0), mask=fill_mask)

    # Combine shadow -> outline -> fill
    combined = Image.alpha_composite(shadow, outline)
    combined = Image.alpha_composite(combined, fill_layer)

    # Subtle dynamic italic slant
    if abs(shear) > 1e-4:
        # Affine transform: x' = x + shear * (y - ch/2)
        shift_x = -shear * (ch / 2.0)
        combined = combined.transform(
            (cw, ch),
            Image.Transform.AFFINE,
            (1.0, shear, shift_x, 0.0, 1.0, 0.0),
            resample=Image.Resampling.BICUBIC,
        )

    # Trim alpha bbox so placement at (x, y) is exact and never clipped on the left
    alpha_box = combined.getbbox()
    if alpha_box:
        combined = combined.crop(alpha_box)
    base.alpha_composite(combined, (x, y))
    return (x, y, x + combined.width, y + combined.height)


def _draw_curved_red_arrow(base: Image.Image, start: tuple[int, int], ctrl: tuple[int, int], tip: tuple[int, int]) -> None:
    """Draw a bold cartoon curved red arrow with thick black outline (2x supersampled)."""
    scale = 2
    W2, H2 = base.width * scale, base.height * scale
    layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    p0 = (start[0] * scale, start[1] * scale)
    p1 = (ctrl[0] * scale, ctrl[1] * scale)
    p2 = (tip[0] * scale, tip[1] * scale)

    # Sample quadratic Bezier curve up to t=0.84 (leaving room for arrowhead)
    pts: list[tuple[float, float]] = []
    steps = 40
    for i in range(steps + 1):
        t = (i / steps) * 0.84
        mt = 1.0 - t
        px = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        py = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        pts.append((px, py))

    # Tangent at tip (t -> 1)
    tx = 2 * (p2[0] - p1[0])
    ty = 2 * (p2[1] - p1[1])
    tlen = math.hypot(tx, ty) or 1.0
    ux, uy = tx / tlen, ty / tlen
    nx, ny = -uy, ux

    # Arrowhead triangle
    head_len = 56 * scale
    head_half_w = 34 * scale
    base_pt = (p2[0] - ux * head_len, p2[1] - uy * head_len)
    left_pt = (base_pt[0] + nx * head_half_w, base_pt[1] + ny * head_half_w)
    right_pt = (base_pt[0] - nx * head_half_w, base_pt[1] - ny * head_half_w)
    head_poly = [p2, left_pt, right_pt]

    # Helper to draw tapered curved shaft
    def draw_shaft(extra_r: float, color: tuple[int, int, int, int]):
        for i, (cx, cy) in enumerate(pts):
            frac = i / max(len(pts) - 1, 1)
            r = (9 + 11 * frac) * scale + extra_r
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)

    # Shadow
    shadow = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    off = 6 * scale
    for i, (cx, cy) in enumerate(pts):
        frac = i / max(len(pts) - 1, 1)
        r = (9 + 11 * frac + 7) * scale
        sd.ellipse((cx - r + off, cy - r + off, cx + r + off, cy + r + off), fill=(0, 0, 0, 180))
    sd.polygon([(x + off, y + off) for x, y in head_poly], fill=(0, 0, 0, 180))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=6))

    # Thick black outline
    draw_shaft(7.5 * scale, (0, 0, 0, 255))
    # Inflated arrowhead for crisp black outline
    out_head = [
        (p2[0] + ux * 11 * scale, p2[1] + uy * 11 * scale),
        (left_pt[0] + nx * 10 * scale - ux * 7 * scale, left_pt[1] + ny * 10 * scale - uy * 7 * scale),
        (right_pt[0] - nx * 10 * scale - ux * 7 * scale, right_pt[1] - ny * 10 * scale - uy * 7 * scale),
    ]
    d.polygon(out_head, fill=(0, 0, 0, 255))

    # Bright red fill
    draw_shaft(0.0, (255, 34, 34, 255))
    d.polygon(head_poly, fill=(255, 34, 34, 255))

    # Subtle glossy highlight along upper curve
    for i in range(6, len(pts) - 4):
        cx, cy = pts[i]
        r = 3.2 * scale
        d.ellipse((cx - r - 3 * scale, cy - r - 4 * scale, cx + r - 3 * scale, cy + r - 4 * scale), fill=(255, 145, 120, 140))

    combined = Image.alpha_composite(shadow, layer)
    combined = combined.resize((base.width, base.height), Image.Resampling.LANCZOS)
    base.alpha_composite(combined)


def _draw_redeem_box(
    base: Image.Image,
    x: int,
    y: int,
    w: int,
    h: int,
    secret_code: str,
) -> tuple[int, int]:
    """Draw stylized Roblox code redeem box with yellow CODE badge, HEAVILY CENSORED unreadable code, and REDEEM button.

    Returns the (cx, bottom_y) target point of the REDEEM button for the curved red arrow.
    """
    # Subtle golden glow behind box
    glow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle([x - 6, y - 6, x + w + 6, y + h + 6], radius=24, fill=(255, 200, 30, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=14))
    base.alpha_composite(glow)

    # Drop shadow
    sh = Image.new("RGBA", base.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([x + 6, y + 10, x + w + 6, y + h + 10], radius=22, fill=(0, 0, 0, 210))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=8))
    base.alpha_composite(sh)

    d = ImageDraw.Draw(base)

    # Main dark bar with crisp black outer rim + bright gold inner rim
    d.rounded_rectangle([x - 4, y - 4, x + w + 4, y + h + 4], radius=24, fill=(0, 0, 0, 255))
    d.rounded_rectangle([x, y, x + w, y + h], radius=20, fill=(14, 18, 30, 250), outline=(250, 204, 21, 255), width=4)

    # Inner recessed input bar
    pad = 14
    badge_w = 84
    btn_w = 178
    inner_h = h - pad * 2
    inner_y1 = y + pad
    inner_y2 = y + h - pad

    # 1) Left yellow CODE ticket badge
    bx1 = x + pad
    bx2 = bx1 + badge_w
    d.rounded_rectangle([bx1, inner_y1 + 6, bx2, inner_y2 - 6], radius=12, fill=(255, 210, 20, 255), outline=(0, 0, 0, 255), width=3)
    f_badge = _load_font(["PlusJakartaSans-VariableFont_wght.ttf", "Inter-VariableFont_opsz,wght.ttf"], 22, weight=900)
    d.text(((bx1 + bx2) // 2, (inner_y1 + inner_y2) // 2), "CODE", font=f_badge, fill=(14, 18, 30, 255), anchor="mm")

    # 2) Center input well with HEAVILY CENSORED / BLURRED code (100% unreadable)
    cx1 = bx2 + 12
    cx2 = x + w - pad - btn_w - 12
    d.rounded_rectangle([cx1, inner_y1 + 4, cx2, inner_y2 - 4], radius=12, fill=(8, 11, 20, 255), outline=(65, 80, 115, 200), width=2)

    # Render secret code text on separate strip, then pixelate + heavy Gaussian blur so it is GUARANTEED unreadable
    well_w = max(cx2 - cx1 - 12, 40)
    well_h = max(inner_y2 - inner_y1 - 12, 24)
    code_strip = Image.new("RGBA", (well_w, well_h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(code_strip)
    f_code = _load_font(["GeistMono-VariableFont_wght.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 34, weight=800)
    disp = (secret_code or "SECRET2026").upper()[:12]
    if len(disp) < 8:
        disp = (disp + "2026FREE")[:10]
    cd.text((well_w // 2, well_h // 2), disp, font=f_code, fill=(245, 248, 255, 255), anchor="mm")

    # Step A: Strong pixelation (shrink to ~1/10 size, blow back up with NEAREST)
    px_w = max(14, well_w // 10)
    px_h = max(5, well_h // 10)
    censored = code_strip.resize((px_w, px_h), Image.Resampling.BILINEAR).resize(
        (well_w, well_h), Image.Resampling.NEAREST
    )
    # Step B: Heavy Gaussian blur on top of pixelation so zero letter shapes survive
    censored = censored.filter(ImageFilter.GaussianBlur(radius=7.5))
    # Slight brightness boost so the blurred secret bar still reads visually as hidden text
    r_c, g_c, b_c, a_c = censored.split()
    a_c = a_c.point(lambda v: min(255, int(v * 1.35)))
    censored = Image.merge("RGBA", (r_c, g_c, b_c, a_c))
    base.alpha_composite(censored, (cx1 + 6, inner_y1 + 6))

    # 3) Right bright yellow REDEEM button
    rx1 = x + w - pad - btn_w
    rx2 = x + w - pad
    # Gradient button fill
    btn_grad = _make_vertical_gradient(btn_w, inner_h, (255, 232, 48), (255, 174, 0))
    btn_mask = Image.new("L", (btn_w, inner_h), 0)
    ImageDraw.Draw(btn_mask).rounded_rectangle([0, 0, btn_w - 1, inner_h - 1], radius=14, fill=255)
    base.paste(btn_grad, (rx1, inner_y1), mask=btn_mask)
    d.rounded_rectangle([rx1, inner_y1, rx2, inner_y2], radius=14, outline=(0, 0, 0, 255), width=4)
    # Subtle top shine inside button
    d.rounded_rectangle([rx1 + 6, inner_y1 + 4, rx2 - 6, inner_y1 + 12], radius=4, fill=(255, 255, 220, 110))

    f_btn = _load_font(["PlusJakartaSans-VariableFont_wght.ttf", "Inter-VariableFont_opsz,wght.ttf"], 32, weight=900)
    d.text(((rx1 + rx2) // 2, (inner_y1 + inner_y2) // 2 + 1), "REDEEM", font=f_btn, fill=(12, 14, 22, 255), anchor="mm")

    return ((rx1 + rx2) // 2, inner_y2 + 6)


def generate_thumbnail(
    game_name: str,
    out_jpg: Path,
    *,
    universe_id: int | None = None,
    bg_image: Path | Image.Image | None = None,
    best_code: str = "NEWCODE2026",
    year: int | None = None,
    prefer_image_index: int = 0,
) -> Path:
    """Render a 1280x720 high-CTR @RobloxCodesDaily thumbnail and save as JPEG."""
    yr = year or dt.date.today().year
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    # 1) Load highest-res background artwork
    src_img: Image.Image | None = None
    if isinstance(bg_image, Image.Image):
        src_img = bg_image.convert("RGB")
    elif bg_image is not None and Path(bg_image).exists():
        src_img = Image.open(bg_image).convert("RGB")

    if src_img is None and universe_id is not None:
        src_img = fetch_best_roblox_artwork(int(universe_id), prefer_index=prefer_image_index)

    if src_img is not None:
        # High-quality LANCZOS fit to 1280x720 + subtle sharpen & pop
        # Bias crop slightly toward the right (centering=(0.65, 0.45)) if aspect differs
        bg = ImageOps.fit(src_img, (TW, TH), method=Image.Resampling.LANCZOS, centering=(0.65, 0.45))
        bg = bg.filter(ImageFilter.UnsharpMask(radius=1.3, percent=135, threshold=3))
        bg = ImageEnhance.Brightness(bg).enhance(1.05)
        bg = ImageEnhance.Contrast(bg).enhance(1.12)
        bg = ImageEnhance.Color(bg).enhance(1.18)
        canvas = bg.convert("RGBA")
    else:
        canvas = Image.new("RGBA", (TW, TH), (14, 20, 36, 255))

    # 2) Smooth dark gradient on the left so text pops while right game artwork stays bright & sharp
    grad = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    grad_w = int(TW * 0.66)
    for gx in range(grad_w):
        t = gx / grad_w
        alpha = int(225 * ((1.0 - t) ** 1.45))
        gd.line([(gx, 0), (gx, TH)], fill=(8, 11, 20, alpha))

    canvas = Image.alpha_composite(canvas, grad)

    # 3) Headlines — strictly inside SAFE_X (58px), zero clipping
    f_all_new = _load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 144)
    f_codes_yr = _load_font(["LuckiestGuy-Regular.ttf", "PlusJakartaSans-VariableFont_wght.ttf"], 114)

    box1 = _draw_styled_headline(
        canvas,
        "ALL NEW",
        x=SAFE_X,
        y=56,
        font=f_all_new,
        top_rgb=(110, 255, 45),   # bright neon lime-green
        bot_rgb=(36, 224, 0),     # punchy neon green
        stroke_width=14,
        shadow_offset=(7, 10),
        shear=-0.06,
    )

    box2 = _draw_styled_headline(
        canvas,
        f"CODES {yr}",
        x=SAFE_X,
        y=box1[3] - 4,
        font=f_codes_yr,
        top_rgb=(255, 78, 36),    # vivid red-orange top
        bot_rgb=(228, 18, 18),    # deep punchy red bottom
        stroke_width=14,
        shadow_offset=(7, 10),
        shear=-0.06,
    )

    # 4) Stylized Roblox Code Redeem Box (below CODES 2026)
    rbox_y = box2[3] + 24
    rbox_w = 606
    rbox_h = 112
    redeem_target = _draw_redeem_box(canvas, SAFE_X, rbox_y, rbox_w, rbox_h, best_code)

    # 5) Curved red arrow pointing up-right to the REDEEM button
    arrow_start = (SAFE_X + 275, rbox_y + rbox_h + 110)
    arrow_ctrl = (SAFE_X + 435, rbox_y + rbox_h + 102)
    arrow_tip = (redeem_target[0] - 8, redeem_target[1] - 4)
    _draw_curved_red_arrow(canvas, arrow_start, arrow_ctrl, arrow_tip)

    # 6) Subtle clean game name strip bottom-left (never clipped)
    d = ImageDraw.Draw(canvas)
    label = game_name.upper().strip()
    if len(label) > 26:
        label = label[:25].rstrip() + "…"
    f_game = _load_font(["PlusJakartaSans-VariableFont_wght.ttf", "Inter-VariableFont_opsz,wght.ttf"], 28, weight=900)
    tb = d.textbbox((0, 0), label, font=f_game)
    tw = tb[2] - tb[0]
    pill_x1 = SAFE_X
    pill_y1 = TH - 78
    pill_x2 = pill_x1 + tw + 56
    pill_y2 = TH - 32
    d.rounded_rectangle([pill_x1, pill_y1, pill_x2, pill_y2], radius=14, fill=(10, 14, 24, 215), outline=(74, 222, 128, 220), width=3)
    # Small green live dot
    dot_cy = (pill_y1 + pill_y2) // 2
    d.ellipse([pill_x1 + 16, dot_cy - 6, pill_x1 + 28, dot_cy + 6], fill=(74, 222, 128, 255))
    d.text((pill_x1 + 38, dot_cy), label, font=f_game, fill=(255, 255, 255, 255), anchor="lm")

    canvas.convert("RGB").save(out_jpg, format="JPEG", quality=93, optimize=True, subsampling=0)
    return out_jpg


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate 1280x720 @RobloxCodesDaily thumbnail")
    ap.add_argument("--game", required=True, help="Game name (e.g. RIVALS)")
    ap.add_argument("--universe-id", type=int, default=None, help="Roblox universeId for official HD artwork")
    ap.add_argument("--bg-image", default=None, help="Optional local background image path")
    ap.add_argument("--code", default="SECRET2026", help="Sample code (rendered heavily censored/blurred)")
    ap.add_argument("--year", type=int, default=None)
    ap.add_argument("--prefer-index", type=int, default=0)
    ap.add_argument("--out", required=True, help="Output JPEG path")
    args = ap.parse_args()

    out = generate_thumbnail(
        game_name=args.game,
        out_jpg=Path(args.out),
        universe_id=args.universe_id,
        bg_image=Path(args.bg_image) if args.bg_image else None,
        best_code=args.code,
        year=args.year,
        prefer_image_index=args.prefer_index,
    )
    print(f"Saved {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
