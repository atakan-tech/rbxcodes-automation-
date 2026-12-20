#!/usr/bin/env python3
"""Instagram feed post: TOP 5 ROBLOX GAMES WITH WORKING CODES (1080x1350)."""
import json, sys, urllib.request, argparse
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
HERE = Path(__file__).resolve().parent
FONTS = HERE / "fonts"
W, H = 1080, 1350
DEFAULT = ["king-legacy", "blox-fruits", "rivals", "fisch", "blue-lock-rivals"]

def font(name, size, wght=None):
    f = ImageFont.truetype(str(FONTS / name), size)
    if wght:
        try: f.set_variation_by_axes([wght] if "Inter" not in name else [14, wght])
        except Exception:
            try: f.set_variation_by_axes([wght])
            except Exception: pass
    return f

def fetch():
    req = urllib.request.Request("https://rbxcodes.online/codes.json", headers={"User-Agent": "Mozilla/5.0 rbxcodes-bot"})
    return json.load(urllib.request.urlopen(req, timeout=30))["games"]

def pick(games, slugs):
    by = {g["slug"]: g for g in games}
    out = [by[s] for s in slugs if s in by and by[s].get("activeCount", 0) > 0]
    for g in sorted(games, key=lambda g: -g.get("activeCount", 0)):
        if len(out) >= 5: break
        if g not in out: out.append(g)
    return out[:5]

def fit(d, text, fnt_name, size, maxw, wght=None):
    while size > 20:
        f = font(fnt_name, size, wght)
        if d.textlength(text, font=f) <= maxw: return f
        size -= 2
    return font(fnt_name, size, wght)

def render(games, out):
    img = Image.new("RGB", (W, H))
    top, bot = (0x0B, 0x10, 0x20), (0x13, 0x1B, 0x36)
    px = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        px.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0)); g = ImageDraw.Draw(glow)
    g.ellipse([-200, -250, 700, 450], fill=(34, 211, 238, 70))
    g.ellipse([500, 900, 1350, 1600], fill=(74, 222, 128, 55))
    glow = glow.filter(ImageFilter.GaussianBlur(140))
    img = Image.alpha_composite(img.convert("RGBA"), glow)
    d = ImageDraw.Draw(img)
    GREEN, CYAN, WHITE, MUTED = (74, 222, 128), (34, 211, 238), (245, 247, 255), (148, 163, 200)
    # badge
    bf = font("PlusJakartaSans-VariableFont_wght.ttf", 28, 800)
    bt = "RBXCODES.ONLINE \u2022 VERIFIED DAILY"
    bw = d.textlength(bt, font=bf) + 56
    bx = (W - bw) / 2
    d.rounded_rectangle([bx, 70, bx + bw, 124], 27, fill=(20, 30, 58), outline=CYAN, width=2)
    d.text((W / 2, 97), bt, font=bf, fill=CYAN, anchor="mm")
    tf = fit(d, "TOP 5 ROBLOX GAMES", "LuckiestGuy-Regular.ttf", 104, W - 120)
    d.text((W / 2, 215), "TOP 5 ROBLOX GAMES", font=tf, fill=WHITE, anchor="mm")
    hf = fit(d, "WITH WORKING CODES", "LuckiestGuy-Regular.ttf", 80, W - 160)
    hl = Image.new("RGBA", (W, H), (0, 0, 0, 0)); hd = ImageDraw.Draw(hl)
    hd.text((W / 2, 315), "WITH WORKING CODES", font=hf, fill=GREEN + (255,), anchor="mm")
    img = Image.alpha_composite(img, hl.filter(ImageFilter.GaussianBlur(14)))
    img = Image.alpha_composite(img, hl); d = ImageDraw.Draw(img)
    # cards
    y0, ch, gap, x0, x1 = 400, 136, 24, 70, W - 70
    for i, gm in enumerate(games):
        y = y0 + i * (ch + gap)
        card = Image.new("RGBA", (W, H), (0, 0, 0, 0)); cd = ImageDraw.Draw(card)
        cd.rounded_rectangle([x0, y, x1, y + ch], 30, fill=(255, 255, 255, 18), outline=(255, 255, 255, 40), width=2)
        img = Image.alpha_composite(img, card); d = ImageDraw.Draw(img)
        col = GREEN if i == 0 else CYAN
        d.rounded_rectangle([x0 + 24, y + 24, x0 + 112, y + ch - 24], 22, fill=col)
        d.text((x0 + 68, y + ch / 2 + 3), f"#{i+1}", font=font("LuckiestGuy-Regular.ttf", 46), fill=(11, 16, 32), anchor="mm")
        pill = f"{gm['activeCount']} CODES"
        pf = font("PlusJakartaSans-VariableFont_wght.ttf", 32, 800)
        pw = d.textlength(pill, font=pf) + 48
        d.rounded_rectangle([x1 - 28 - pw, y + 38, x1 - 28, y + ch - 38], 30, fill=(20, 60, 45), outline=GREEN, width=2)
        d.text((x1 - 28 - pw / 2, y + ch / 2), pill, font=pf, fill=GREEN, anchor="mm")
        maxw = (x1 - 28 - pw - 30) - (x0 + 140)
        nf = fit(d, gm["name"], "PlusJakartaSans-VariableFont_wght.ttf", 46, maxw, 800)
        d.text((x0 + 140, y + ch / 2), gm["name"], font=nf, fill=WHITE, anchor="lm")
    # CTA
    cy = 1215
    d.rounded_rectangle([60, cy, W - 60, cy + 84], 42, fill=GREEN)
    ct = "1-TAP COPY \u2022 NO FAKE CODES \u2022 RBXCODES.ONLINE"
    cf = fit(d, ct, "PlusJakartaSans-VariableFont_wght.ttf", 34, W - 180, 800)
    d.text((W / 2, cy + 43), ct, font=cf, fill=(11, 16, 32), anchor="mm")
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, "JPEG", quality=95, subsampling=0)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE.parents[1] / "output" / "instagram" / "website-post-1.jpg"))
    ap.add_argument("--slugs", default=",".join(DEFAULT))
    a = ap.parse_args()
    games = pick(fetch(), a.slugs.split(","))
    render(games, Path(a.out))
    print(json.dumps([(g["name"], g["activeCount"]) for g in games]))
