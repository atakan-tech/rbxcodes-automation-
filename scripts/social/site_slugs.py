"""Canonical site slugs for post links (GB-20).

Social posts used to build /codes/<slug> from raw Roblox names or stale data
slugs (e.g. "[🎄2] Hide & Block⛏️" -> 2-hide-block), which 404 on the site.
canonical_slug() maps any slug/name to the slug the live sitemap uses.
No network in tests: call set_known_slugs() or set RBX_SITE_SLUGS_OFFLINE=1.
"""
from __future__ import annotations

import os
import re
import sys
import unicodedata
import urllib.request

SITE = "https://rbxcodes.online"
UA = "RBXCodesHealthCheck/1.0"
_STOP = {"and", "the", "of", "a", "codes", "code", "roblox", "part", "new", "now", "update", "upd",
         "xmas", "event", "free", "x2", "2x", "beta", "alpha"}
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")
_known: set[str] | None = None
_by_uid: dict[str, str] = {}
REGISTRY_URL = "https://raw.githubusercontent.com/ymptbpws5d-glitch/rbxcodes-automation-/main/data/registry-slugs.json"
_LOCAL_REGISTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "registry-slugs.json")


def site_slugify(name: str) -> str:
    """Same rules as the Worker's slugify()."""
    s = re.sub(r"\[[^\]]*\]", " ", str(name or ""))
    s = _EMOJI.sub(" ", s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:72]
    return s or "game"


def tokens(text: str) -> list[str]:
    s = re.sub(r"\[[^\]]*\]", " ", str(text or ""))
    s = _EMOJI.sub(" ", s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower().replace("&", " ")
    s = re.sub(r"\bpart[\s-]*\d+\b", " ", s)
    return [t for t in re.split(r"[^a-z0-9]+", s) if t and t not in _STOP and not re.fullmatch(r"\d{1,3}", t)]


def set_known_slugs(slugs) -> None:
    global _known
    _known = set(slugs) if slugs is not None else None


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def known_slugs() -> set[str]:
    global _known
    if _known is not None:
        return _known
    found: set[str] = set()
    offline = os.environ.get("RBX_SITE_SLUGS_OFFLINE") == "1" or "unittest" in sys.modules
    if not offline:
        try:
            index = _fetch(SITE + "/sitemap.xml")
            for loc in re.findall(r"<loc>([^<]+/sitemap/games/\d+\.xml)</loc>", index):
                found.update(re.findall(r"rbxcodes\.online/codes/([a-z0-9-]+)</loc>", _fetch(loc)))
        except Exception:
            found = set()
        try:
            import json
            if os.path.exists(_LOCAL_REGISTRY):
                reg = json.load(open(_LOCAL_REGISTRY, encoding="utf-8"))
            else:
                reg = json.loads(_fetch(REGISTRY_URL))
            for uid, sl in (reg.items() if isinstance(reg, dict) else []):
                # only slugs the live sitemap serves (registry also has hidden games)
                if isinstance(sl, str) and sl in found:
                    _by_uid[str(uid)] = sl
        except Exception:
            pass
    _known = found
    return found


def canonical_slug(slug: str, name: str | None = None, known: set[str] | None = None, universe_id=None) -> str:
    slug = str(slug or "").strip().lower()
    k = known if known is not None else known_slugs()
    if universe_id and str(universe_id) in _by_uid and known is None:
        return _by_uid[str(universe_id)]
    if not k or slug in k:
        return slug or (site_slugify(name) if name else slug)
    if name:
        s2 = site_slugify(name)
        if s2 in k:
            return s2
    q = set(tokens(slug)) | (set(tokens(name)) if name else set())
    if not q:
        return slug
    best, best_score = None, 0.0
    for cand in k:
        gs = set(tokens(cand))
        if not gs:
            continue
        inter = len(q & gs)
        if not inter:
            continue
        score = 2 * inter / (len(q) + len(gs))
        if score > best_score or (score == best_score and best is not None and len(cand) < len(best)):
            best, best_score = cand, score
    need = 0.99 if len(q) == 1 else 0.6
    return best if best and best_score >= need else slug


def game_url(slug: str, name: str | None = None, query: str = "") -> str:
    url = f"{SITE}/codes/{canonical_slug(slug, name)}"
    return url + (("?" + query.lstrip("?")) if query else "")


def fix_url(url: str, name: str | None = None) -> str:
    """Rewrite an existing rbxcodes.online/codes/<slug> URL to the canonical slug."""
    m = re.match(r"^(https://rbxcodes\.online(?:/[a-z]{2})?/codes/)([a-z0-9-]+)(.*)$", str(url or ""))
    if not m:
        return url
    return m.group(1) + canonical_slug(m.group(2), name) + m.group(3)
