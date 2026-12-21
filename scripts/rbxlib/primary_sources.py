"""Automatic 0-EUR primary-sources Roblox code discovery pipeline.

Covers every game in the catalog (plus any newly added games via
config/games-catalog.json, data/registry-slugs.json, and live sitemap)
using only public, free APIs and the Python standard library:
  1. Roblox Games Batch API (up to 50 universeIds/request, adaptive fallback)
  2. Roblox Groups API (group shouts + group descriptions, prioritized rotation)
  3. Developer social-link discovery (X/Twitter, YouTube, Discord, Trello)
     from game descriptions and group descriptions/shouts
  4. Public Trello JSON API (https://trello.com/b/{boardId}.json)
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable

from rbxlib.catalog import load_catalog
from rbxlib.codes import extract_codes, normalize_code_key
from rbxlib.http import Client, HttpError
from rbxlib.io import load_json, write_json_if_semantic_change
from rbxlib.runtime import utc_now

GAMES_BATCH_URL = "https://games.roblox.com/v1/games?universeIds={ids}"
GROUPS_BATCH_V2_URL = "https://groups.roblox.com/v2/groups?groupIds={ids}"
GROUP_DETAIL_URL = "https://groups.roblox.com/v1/groups/{group_id}"
TRELLO_BOARD_JSON_URL = "https://trello.com/b/{board_id}.json"

# Extended stopwords & false-positive tokens that frequently appear near "code"/"codes"
EXTRA_FALSE_POSITIVES = {
    "about", "above", "account", "action", "added", "admin", "after", "again",
    "alert", "alpha", "already", "always", "amount", "anime", "announcement",
    "available", "award", "awards", "awesome", "badge", "badges", "balance",
    "banned", "based", "battle", "become", "before", "being", "below", "best",
    "beta", "better", "billion", "block", "blocks", "bonus", "boost", "boosts",
    "boss", "bosses", "bottom", "boxes", "brand", "bring", "broken", "bucks",
    "buddy", "bugs", "build", "bundle", "button", "buying", "cannot", "cards",
    "cash", "chance", "change", "changes", "channel", "character", "chat",
    "check", "chest", "chests", "claim", "class", "click", "close", "closed",
    "club", "coin", "coins", "collect", "color", "combat", "coming", "command",
    "commands", "common", "community", "complete", "console", "contact", "content",
    "control", "controls", "cool", "copy", "could", "count", "create", "created",
    "creator", "credit", "credits", "current", "custom", "daily", "damage", "data",
    "date", "days", "dead", "deal", "default", "defense", "delay", "delete",
    "desc", "description", "detail", "details", "developer", "developers", "devs",
    "diamond", "diamonds", "different", "direct", "discord", "display", "does",
    "doing", "donate", "done", "double", "down", "dragon", "drop", "drops",
    "dungeon", "during", "each", "early", "earn", "easy", "edit", "edition",
    "effect", "effects", "eggs", "either", "element", "else", "email", "emote",
    "emotes", "enable", "enabled", "end", "ended", "ending", "enemies", "enemy",
    "energy", "enjoy", "enough", "enter", "epic", "equip", "error", "event",
    "events", "ever", "every", "everyone", "everything", "example", "exclusive",
    "exist", "experience", "extra", "facebook", "fail", "failed", "fake", "family",
    "fans", "farm", "fast", "faster", "favorite", "favorites", "favourite",
    "feature", "features", "feedback", "fight", "fighting", "files", "final",
    "find", "first", "fixed", "fixes", "floor", "follow", "followers", "following",
    "food", "force", "form", "found", "free", "fresh", "friend", "friends",
    "front", "fruit", "fruits", "full", "future", "gain", "game", "gamepass",
    "gamepasses", "gameplay", "gamer", "games", "gems", "general", "gift", "gifts",
    "give", "giveaway", "giveaways", "given", "gives", "giving", "global", "goal",
    "goals", "going", "gold", "golden", "good", "grand", "great", "grind", "group",
    "groups", "growth", "guide", "guild", "guilds", "guys", "hack", "hacking",
    "half", "hall", "halloween", "hand", "happy", "hard", "have", "head", "health",
    "heavy", "hello", "help", "here", "hero", "heroes", "hidden", "high", "higher",
    "highest", "hint", "hints", "history", "hits", "hold", "home", "hope", "hour",
    "hours", "house", "huge", "human", "hunt", "icon", "idea", "ideas", "idle",
    "image", "important", "improve", "improved", "in-game", "include", "included",
    "includes", "index", "info", "information", "ingame", "input", "inside",
    "instagram", "instead", "into", "intro", "invalid", "inventory", "invite",
    "island", "islands", "issue", "issues", "item", "items", "join", "joined",
    "joining", "just", "keep", "keys", "kill", "kills", "kind", "king", "know",
    "known", "label", "lag", "land", "language", "large", "last", "late", "later",
    "latest", "launch", "launched", "leader", "leaderboard", "leaderboards",
    "league", "learn", "least", "leave", "left", "legend", "legendary", "legends",
    "less", "lets", "level", "levels", "life", "light", "like", "liked", "likes",
    "limit", "limited", "line", "link", "linked", "links", "list", "listed",
    "lists", "little", "live", "load", "loading", "lobby", "local", "location",
    "lock", "locked", "login", "logs", "long", "longer", "look", "looking", "loot",
    "lord", "lose", "loss", "lost", "lots", "love", "lower", "luck", "lucky",
    "made", "magic", "main", "major", "make", "maker", "makes", "making", "many",
    "maps", "mark", "market", "mass", "master", "mastery", "match", "max", "maybe",
    "mean", "means", "mega", "member", "members", "menu", "message", "messages",
    "meta", "method", "might", "milestone", "milestones", "million", "millions",
    "mine", "mini", "minute", "minutes", "miss", "mission", "missions", "mobile",
    "mode", "model", "models", "modes", "mods", "money", "monster", "monsters",
    "month", "monthly", "months", "more", "most", "mount", "mounts", "move",
    "moves", "much", "multi", "multiplier", "music", "must", "mythic", "mythical",
    "name", "named", "names", "near", "need", "needed", "needs", "nerf", "nerfed",
    "never", "newest", "news", "next", "nice", "night", "ninja", "nobody", "none",
    "normal", "note", "notes", "nothing", "notice", "notify", "number", "obtain",
    "offer", "offers", "official", "offline", "often", "okay", "older", "oldest",
    "once", "online", "only", "open", "opened", "opening", "option", "options",
    "order", "original", "other", "others", "ours", "outfit", "outfits", "outside",
    "over", "overall", "owner", "owners", "pack", "packs", "page", "pages", "paid",
    "part", "parts", "party", "pass", "passes", "past", "patch", "patched",
    "patches", "path", "pause", "payment", "peace", "people", "percent", "perfect",
    "perk", "perks", "perm", "permanent", "person", "pets", "phase", "phone",
    "pick", "piece", "pieces", "ping", "place", "places", "plan", "planned",
    "plans", "platform", "play", "played", "player", "players", "playing", "please",
    "plus", "point", "points", "poll", "pool", "popular", "portal", "post",
    "posted", "posts", "potion", "potions", "power", "powers", "practice",
    "premium", "press", "pretty", "prev", "previous", "price", "prices", "private",
    "prize", "prizes", "pro", "probably", "problem", "problems", "profile",
    "progress", "project", "promo", "public", "pull", "purchase", "purchased",
    "push", "quality", "quest", "quests", "queue", "quick", "quickly", "quiet",
    "quite", "race", "races", "raid", "raids", "random", "range", "rank", "ranked",
    "ranks", "rare", "rarity", "rate", "rates", "rating", "reach", "reached",
    "reaches", "reaching", "read", "ready", "real", "really", "reason", "rebirth",
    "rebirths", "receive", "recent", "recently", "record", "redeem", "redeemed",
    "redeeming", "refer", "refresh", "region", "regular", "release", "released",
    "releases", "remain", "remaining", "remember", "remove", "removed", "reopen",
    "repair", "repeat", "replace", "reply", "report", "reported", "reports",
    "request", "require", "required", "requires", "reroll", "rerolls", "reset",
    "resets", "respect", "rest", "restart", "result", "results", "return",
    "returned", "returns", "revamp", "revamped", "reveal", "review", "reward",
    "rewards", "rework", "reworked", "rich", "ride", "right", "ring", "rise",
    "road", "roadmap", "roblox", "robux", "role", "roles", "roll", "rolls", "room",
    "rooms", "round", "rounds", "royal", "rule", "rules", "running", "runs",
    "rush", "safe", "said", "sale", "sales", "same", "save", "saved", "saves",
    "saving", "says", "scale", "scam", "schedule", "school", "score", "scores",
    "screen", "script", "scripts", "search", "season", "seasonal", "seasons",
    "second", "seconds", "secret", "secrets", "section", "security", "seed",
    "seeds", "seem", "seen", "select", "self", "sell", "selling", "send", "sent",
    "series", "server", "servers", "service", "session", "sets", "setting",
    "settings", "setup", "seven", "several", "shadow", "share", "shared", "shield",
    "shift", "shine", "shiny", "ship", "shirt", "shop", "shops", "short", "should",
    "shout", "show", "shown", "shows", "shut", "shutdown", "side", "sign", "silver",
    "similar", "simple", "simulator", "since", "single", "site", "sites", "size",
    "skill", "skills", "skin", "skins", "skip", "slot", "slots", "slow", "small",
    "smaller", "smart", "smooth", "sneak", "sneaks", "social", "socials", "solo",
    "some", "someone", "something", "sometimes", "soon", "sorry", "sort", "soul",
    "souls", "sound", "sounds", "source", "sources", "space", "spawn", "spawns",
    "speak", "special", "speed", "spell", "spells", "spend", "spin", "spins",
    "spirit", "spot", "spring", "squad", "staff", "stage", "stages", "stand",
    "standard", "stands", "star", "stars", "start", "started", "starter",
    "starting", "starts", "stat", "state", "stats", "status", "stay", "step",
    "steps", "still", "stock", "stone", "stop", "stopped", "store", "story",
    "stream", "street", "strength", "strong", "stronger", "studio", "studios",
    "stuff", "style", "styles", "submit", "subscribe", "subscribed", "subscribers",
    "success", "such", "suggest", "suggestion", "suggestions", "summer", "summon",
    "summons", "super", "support", "sure", "survive", "switch", "sword", "swords",
    "system", "systems", "table", "tags", "take", "taken", "takes", "taking",
    "talk", "target", "task", "tasks", "team", "teams", "tech", "tell", "temp",
    "temporary", "terms", "test", "tested", "tester", "testers", "testing", "tests",
    "text", "than", "thank", "thanks", "that", "their", "them", "theme", "then",
    "there", "these", "they", "thing", "things", "think", "third", "this", "those",
    "though", "thousand", "three", "through", "throw", "thumb", "thumbs", "ticket",
    "tickets", "tier", "tiers", "tiktok", "time", "timed", "timer", "times",
    "timing", "tiny", "tips", "title", "titles", "today", "together", "toggle",
    "token", "tokens", "told", "tomorrow", "tons", "took", "tool", "tools", "tops",
    "total", "touch", "tour", "tournament", "tower", "towers", "town", "track",
    "trade", "trades", "trading", "trailer", "train", "training", "trait", "traits",
    "trap", "travel", "treasure", "tree", "trello", "trial", "trials", "trick",
    "tried", "trigger", "triple", "troll", "trophy", "true", "trust", "trying",
    "tube", "tune", "turn", "turns", "tutorial", "twitch", "twitter", "tycoon",
    "type", "types", "typing", "ultimate", "ultra", "under", "understand", "unit",
    "units", "universe", "unknown", "unless", "unlimited", "unlock", "unlocked",
    "unlocks", "unreleased", "until", "upcoming", "update", "updated", "updates",
    "updating", "upgrade", "upgraded", "upgrades", "upload", "upon", "upper",
    "usage", "used", "user", "username", "users", "uses", "using", "usual",
    "usually", "valid", "value", "values", "vault", "version", "versus", "very",
    "video", "videos", "view", "views", "village", "vip", "visit", "visited",
    "visits", "voice", "void", "vote", "voted", "votes", "wait", "waiting", "walk",
    "wall", "want", "wanted", "wants", "warn", "warning", "wars", "watch", "water",
    "wave", "waves", "ways", "weak", "weapon", "weapons", "wear", "weather", "web",
    "website", "week", "weekend", "weekly", "weeks", "welcome", "well", "went",
    "were", "west", "what", "whats", "wheel", "when", "where", "whether", "which",
    "while", "white", "whole", "whom", "whose", "wide", "wiki", "wild", "will",
    "wind", "window", "wings", "winner", "winners", "winning", "wins", "winter",
    "wipe", "wiped", "wish", "with", "within", "without", "word", "words", "work",
    "worked", "working", "works", "world", "worlds", "worth", "would", "wrap",
    "write", "written", "wrong", "xbox", "yeah", "year", "years", "yellow", "yes",
    "yesterday", "yet", "you", "young", "your", "yours", "yourself", "youtube",
    "zero", "zone", "zones",
}

# Social link regexes
X_URL_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?:https?://)?(?:www\.)?(?:twitter\.com|x\.com)/([A-Za-z0-9_]{2,20})(?:/|\b)",
    re.I,
)
X_MENTION_RE = re.compile(
    r"(?i)(?:twitter|x\.com|\bx\b|follow(?:\s+us)?(?:\s+on)?(?:\s+twitter|\s+x))\s*[:\-|]?\s*@([A-Za-z0-9_]{2,20})\b"
)
X_BAD_HANDLES = {
    "home", "explore", "search", "intent", "share", "i", "hashtag", "status",
    "settings", "notifications", "messages", "compose", "login", "signup",
    "roblox", "robloxdevrel", "twitter", "x",
    "games", "groups", "communities", "users", "catalog", "store", "join", "my", "the", "our", "us",
}

YOUTUBE_URL_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?:https?://)?(?:www\.)?youtube\.com/(@[A-Za-z0-9_.\-]{2,40}|c/[A-Za-z0-9_.\-]{2,40}|channel/UC[A-Za-z0-9_\-]{10,32}|user/[A-Za-z0-9_.\-]{2,40})",
    re.I,
)
YOUTUBE_BAD = {"user/roblox", "@roblox"}

DISCORD_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord\.gg|discord\.com/invite|discordapp\.com/invite)/([A-Za-z0-9\-]{2,32})",
    re.I,
)

TRELLO_URL_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?:https?://)?(?:www\.)?trello\.com/b/([A-Za-z0-9]{6,16})(?:/[A-Za-z0-9_\-%]*)?",
    re.I,
)

# Inline code patterns beyond rbxlib.codes.extract_codes (e.g., quoted codes in shouts/descriptions)
QUOTED_CODE_RE = re.compile(
    r"""(?i)\b(?:new\s+|latest\s+|active\s+|free\s+)?code\s*(?:is|=|:|-|->|=>)?\s*["'\x60\u201c\u201d]([A-Za-z0-9][A-Za-z0-9_\-!]{2,31})["'\x60\u201c\u201d]"""
)
INLINE_LABELED_CODE_RE = re.compile(
    r"(?i)\b(?:(?:new|latest|active|working|free|expired|old)\s+)?codes?\s*[:=]\s*([A-Za-z0-9][A-Za-z0-9_\-!]{2,31})(?:\s*[-\u2013\u2014|]\s*([^\n!.]{2,80}))?"
)
TRELLO_LIST_CODE_RE = re.compile(r"(?i)\b(codes?|redeem|promo|coupons?)\b")
TRELLO_EXPIRED_RE = re.compile(r"(?i)\b(expired|old|inactive|invalid|disabled|removed|archived)\b")
TRELLO_CARD_CODE_RE = re.compile(
    r"""^\s*(?:[-*\u2022]\s*)?["'\x60]?([A-Za-z0-9][A-Za-z0-9_\-!]{2,31})["'\x60]?(?:\s*(?:[-\u2013\u2014:|=>]|->|\()\s*(.*))?$"""
)


def is_high_confidence_code(token: str) -> bool:
    """Filter out common English words, UI nouns, URLs, and weak tokens."""
    if not token:
        return False
    clean = token.strip().strip("\x60\"'.,;()[]{}")
    if len(clean) < 3 or len(clean) > 32:
        return False
    if clean.isdigit() and len(clean) < 4:
        return False
    low = clean.casefold()
    if low in EXTRA_FALSE_POSITIVES:
        return False
    if low.startswith(("http", "www.", "discord", "trello", "twitter", "youtube")):
        return False
    has_digit = any(c.isdigit() for c in clean)
    has_upper = any(c.isupper() for c in clean)
    has_sym = any(c in "_-!" for c in clean)
    if not (has_digit or has_upper or has_sym):
        return False
    if not has_digit and not has_sym and clean[0].isupper() and clean[1:].islower():
        if low in EXTRA_FALSE_POSITIVES or len(clean) <= 5:
            return False
    return True


HIGH_CONFIDENCE_SOURCE_MAP = {
    "roblox_description": "roblox-description",
    "roblox_group_shout": "roblox-group-shout",
}

HIGH_CONFIDENCE_STOPWORDS = EXTRA_FALSE_POSITIVES | {
    "update", "free", "like", "likes", "game", "games", "group", "discord", "roblox",
    "new", "code", "codes", "redeem", "thank", "thanks", "soon", "here", "more",
    "link", "join", "play", "coming", "patch", "fixes", "event", "reward", "rewards",
    "bonus", "active", "expired", "working", "today", "beta", "alpha", "vip", "admin",
    "mod", "dev", "server", "shop", "store", "trade", "help", "info", "rules", "faq",
    "wiki", "twitter", "youtube", "tiktok", "trello", "none", "tba", "tbd", "yes", "no",
    "all", "the", "and", "for", "with", "from", "your", "our", "out", "now", "get",
    "use", "try", "off", "win", "pro", "max", "top", "big", "fun", "lol", "omg", "wow",
    "hey", "bye", "day", "gift", "gifts", "pack", "packs", "cash", "gems", "coins",
    "gold", "boost", "luck", "skin", "skins", "item", "items", "pet", "pets", "box",
    "crate", "spin", "spins", "roll", "rolls", "key", "keys", "pass", "gamepass",
    "christmas", "winter", "summer", "halloween", "release", "secret", "special", "promo",
}

AUTO_PROMOTE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-!]{2,23}$")
DATE_LIKE_RE = re.compile(
    r"^(?:\d{4}|\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?|\d{4}-\d{1,2}(?:-\d{1,2})?)$"
)
URL_OR_HANDLE_FRAGMENTS = (
    "http", "www.", ".com", ".gg", ".net", ".org", ".io", "@",
    "discord", "trello", "twitter", "youtube", "tiktok",
)


def is_high_confidence_primary_candidate(candidate: dict) -> bool:
    """Strict gate for auto-promoting official Roblox description/group-shout codes live.

    Requires:
      - Official primary source (roblox_description or roblox_group_shout) and active status
      - Strict token hygiene (length 3-24, no stopwords, no pure numbers/dates, no URLs/handles)
      - Explicit code-announcement context immediately next to the token
      - No expired, milestone ("next code at ..."), or non-promo ("floor code") context
    """
    if not isinstance(candidate, dict):
        return False
    if candidate.get("sourceType") not in HIGH_CONFIDENCE_SOURCE_MAP:
        return False
    if str(candidate.get("status") or "").casefold() != "active":
        return False

    code = str(candidate.get("code") or "").strip()
    if len(code) < 3 or len(code) > 24:
        return False
    if not AUTO_PROMOTE_TOKEN_RE.match(code):
        return False
    if code.isdigit() or DATE_LIKE_RE.match(code):
        return False

    low = code.casefold()
    if low in HIGH_CONFIDENCE_STOPWORDS:
        return False
    if any(frag in low for frag in URL_OR_HANDLE_FRAGMENTS):
        return False

    snippet = str(candidate.get("snippet") or "")
    if not snippet:
        return False

    esc = re.escape(code)
    q = r"""["'\x60\u201c\u201d]?"""
    # Reject truncated tokens immediately followed by version dot or backslash (e.g. V1.2.0 or PET\1BVISITS)
    boundary_end = r"(?=$|(?![A-Za-z0-9_\-!\\])(?!\.[A-Za-z0-9]))"

    # Reject milestone announcements ("next code at 50K", "Next Code: 120K likes")
    if re.search(
        rf"(?i)\bnext\s+codes?\s*(?:at|@|:|=|-)?\s*{q}{esc}{q}{boundary_end}",
        snippet,
    ):
        return False
    if re.search(
        rf"(?i)\b(?:new|another)\s+codes?\s*(?:at|@)\s*{q}{esc}{q}{boundary_end}",
        snippet,
    ):
        return False

    # Reject non-promo codes (door/floor/safe/pin/vault/room/error/invite codes)
    if re.search(
        rf"(?i)\b(?:floor|door|safe|pin|gate|vault|room|pass|zip|area|qr|access|invite|server|error)\s+code\s*[:=\-]?\s*{q}{esc}{q}{boundary_end}",
        snippet,
    ):
        return False

    # Reject expired/previous/old/removed context around the token
    if re.search(
        rf"(?i)\b(?:expired|old|previous|prev|invalid|inactive|removed|patched)\s+(?:codes?\s*[:=\-]?\s*)?{q}{esc}{q}{boundary_end}",
        snippet,
    ):
        return False
    if re.search(
        rf"(?i){q}{esc}{q}\s*(?:\(|\[|-|:)?\s*\b(?:expired|invalid|old|inactive|removed)\b",
        snippet,
    ):
        return False

    direct_patterns = (
        rf"(?i)\b(?:use|redeem|enter|try|claim)\s+(?:the\s+)?(?:(?:new|latest|active|free|working|bonus|secret|special|promo|gift)\s+)?codes?\s*(?:is|=|:|-|\u2013|\u2014|->|=>)?\s*{q}{esc}{q}{boundary_end}",
        rf"(?i)\bcodes?\s*(?:is|are|=|:|-|\u2013|\u2014|->|=>)\s*{q}{esc}{q}{boundary_end}",
        rf"""(?i)\b(?:new|latest|active|current|working|free|bonus|secret|special|promo|gift)\s+code\s+["'\x60\u201c\u201d]{esc}["'\x60\u201c\u201d]{boundary_end}""",
        rf"(?i)(?:^|\s)!code\s+{esc}{boundary_end}",
        rf"""(?i)\bcodes?\s*[:=]\s*(?:["'\x60\u201c\u201d]?[A-Za-z0-9_\-!]{{3,24}}["'\x60\u201c\u201d]?\s*[,/|]\s*){{1,6}}{q}{esc}{q}{boundary_end}""",
    )
    return any(re.search(pat, snippet) for pat in direct_patterns)


def candidate_to_code_found(candidate: dict) -> dict:
    """Convert a high-confidence primary candidate into a merge_codes found item."""
    source_type = str(candidate.get("sourceType") or "roblox_description")
    return {
        "gameSlug": str(candidate["slug"]),
        "gameName": str(candidate["game"]),
        "universeId": int(candidate["universeId"]),
        "code": str(candidate["code"]).strip(),
        "reward": str(candidate.get("reward") or "").strip(),
        "status": "active",
        "sourceUrl": str(candidate["sourceUrl"]),
        "source": HIGH_CONFIDENCE_SOURCE_MAP.get(source_type, "roblox-description"),
        "official": True,
    }


def split_primary_candidates(
    candidates: list[dict],
    existing_codes: list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Split candidates into (auto_promoted_found, review_only_candidates).

    Deduplicates case-insensitively against existing_codes and within the batch.
    """
    existing_by_uid: set[tuple[int, str]] = set()
    existing_by_slug: set[tuple[str, str]] = set()
    for rec in existing_codes or []:
        if not isinstance(rec, dict) or not rec.get("code"):
            continue
        ck = normalize_code_key(rec["code"])
        if rec.get("universeId"):
            existing_by_uid.add((int(rec["universeId"]), ck))
        if rec.get("gameSlug"):
            existing_by_slug.add((str(rec["gameSlug"]).strip().casefold(), ck))

    promoted: list[dict] = []
    review_only: list[dict] = []
    seen_promoted: set[tuple[int, str]] = set()

    for cand in candidates:
        if not isinstance(cand, dict) or not cand.get("code"):
            continue
        uid = int(cand.get("universeId") or 0)
        slug_key = str(cand.get("slug") or "").strip().casefold()
        code_key = normalize_code_key(cand["code"])

        if (uid, code_key) in existing_by_uid or (slug_key, code_key) in existing_by_slug:
            continue

        if is_high_confidence_primary_candidate(cand):
            if (uid, code_key) not in seen_promoted:
                seen_promoted.add((uid, code_key))
                promoted.append(candidate_to_code_found(cand))
        else:
            review_only.append(cand)

    return promoted, review_only


def extract_social_links(text: str | None) -> dict[str, list[str]]:
    """Extract official X handles, YouTube channels, Discord invites, and Trello boards from text."""
    if not text:
        return {"xHandles": [], "youtubeChannels": [], "discordInvites": [], "trelloBoards": []}

    x_handles: list[str] = []
    seen_x: set[str] = set()
    for match in list(X_URL_RE.finditer(text)) + list(X_MENTION_RE.finditer(text)):
        handle = match.group(1).strip().lstrip("@")
        key = handle.casefold()
        if len(handle) < 2 or key in X_BAD_HANDLES or key in seen_x:
            continue
        seen_x.add(key)
        x_handles.append(f"@{handle}")

    yt_channels: list[str] = []
    seen_yt: set[str] = set()
    for match in YOUTUBE_URL_RE.finditer(text):
        path = match.group(1).rstrip("/")
        key = path.casefold()
        if key in YOUTUBE_BAD or key in seen_yt:
            continue
        seen_yt.add(key)
        yt_channels.append(f"https://www.youtube.com/{path}")

    discord_invites: list[str] = []
    seen_dc: set[str] = set()
    for match in DISCORD_URL_RE.finditer(text):
        invite = match.group(1).strip()
        key = invite.casefold()
        if len(invite) < 2 or key in seen_dc:
            continue
        seen_dc.add(key)
        discord_invites.append(f"https://discord.gg/{invite}")

    trello_boards: list[str] = []
    seen_tr: set[str] = set()
    for match in TRELLO_URL_RE.finditer(text):
        board_id = match.group(1).strip()
        if board_id in seen_tr:
            continue
        seen_tr.add(board_id)
        trello_boards.append(f"https://trello.com/b/{board_id}")

    return {
        "xHandles": x_handles,
        "youtubeChannels": yt_channels,
        "discordInvites": discord_invites,
        "trelloBoards": trello_boards,
    }


def _snippet_around_pos(text: str, idx: int, token_len: int, radius: int = 90) -> str:
    if idx < 0:
        return " ".join(text.split())[:180]
    start = max(0, idx - radius)
    end = min(len(text), idx + token_len + radius)
    snippet = " ".join(text[start:end].split())
    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."
    return snippet[:220]


def _snippet_around(text: str, token: str, radius: int = 90) -> str:
    # Prefer an occurrence on a line that mentions "code" rather than an earlier title word
    tok_low = token.casefold()
    offset = 0
    for line in text.splitlines(keepends=True):
        line_low = line.casefold()
        if "code" in line_low and tok_low in line_low:
            pos = offset + line_low.find(tok_low)
            return _snippet_around_pos(text, pos, len(token), radius=radius)
        offset += len(line)
    idx = text.casefold().find(tok_low)
    return _snippet_around_pos(text, idx, len(token), radius=radius)


def extract_primary_candidates_from_text(text: str | None) -> list[dict]:
    """Extract high-confidence code candidates from a game description or group shout."""
    if not text:
        return []
    found: dict[str, dict] = {}

    for item in extract_codes(text):
        code = item["code"].strip()
        if not is_high_confidence_code(code):
            continue
        key = code.casefold()
        found[key] = {
            "code": code,
            "reward": item.get("reward") or "",
            "status": item.get("status") or "active",
            "snippet": _snippet_around(text, code),
        }

    for match in QUOTED_CODE_RE.finditer(text):
        code = match.group(1).strip()
        if not is_high_confidence_code(code):
            continue
        key = code.casefold()
        if key not in found:
            status = "expired" if TRELLO_EXPIRED_RE.search(match.group(0)) else "active"
            found[key] = {
                "code": code,
                "reward": "",
                "status": status,
                "snippet": _snippet_around(text, code),
            }

    for match in INLINE_LABELED_CODE_RE.finditer(text):
        code = match.group(1).strip()
        if not is_high_confidence_code(code):
            continue
        key = code.casefold()
        if key not in found:
            status = "expired" if TRELLO_EXPIRED_RE.search(match.group(0)) else "active"
            found[key] = {
                "code": code,
                "reward": (match.group(2) or "").strip()[:120],
                "status": status,
                "snippet": _snippet_around(text, code),
            }

    return list(found.values())


def extract_codes_from_trello_board(board_json: dict) -> list[dict]:
    """Extract code candidates from a public Trello board's .json payload."""
    if not isinstance(board_json, dict):
        return []

    lists_by_id: dict[str, dict] = {}
    for lst in board_json.get("lists") or []:
        if not isinstance(lst, dict) or lst.get("closed"):
            continue
        lid = str(lst.get("id") or "")
        if lid:
            lists_by_id[lid] = lst

    board_url = board_json.get("shortUrl") or board_json.get("url") or ""
    found: dict[str, dict] = {}

    for card in board_json.get("cards") or []:
        if not isinstance(card, dict) or card.get("closed"):
            continue
        lid = str(card.get("idList") or "")
        lst = lists_by_id.get(lid)
        if not lst:
            continue
        list_name = str(lst.get("name") or "")
        card_name = str(card.get("name") or "").strip()
        card_desc = str(card.get("desc") or "").strip()

        list_is_codes = bool(TRELLO_LIST_CODE_RE.search(list_name))
        card_is_codes = bool(TRELLO_LIST_CODE_RE.search(card_name))
        if not (list_is_codes or card_is_codes):
            continue

        forced_expired = bool(TRELLO_EXPIRED_RE.search(list_name) or TRELLO_EXPIRED_RE.search(card_name))
        card_url = card.get("shortUrl") or card.get("url") or board_url

        if list_is_codes and not card_is_codes and card_name:
            m = TRELLO_CARD_CODE_RE.match(card_name)
            if m:
                token = m.group(1).strip()
                reward = (m.group(2) or "").strip().rstrip(")")
                if is_high_confidence_code(token):
                    key = token.casefold()
                    status = "expired" if (forced_expired or TRELLO_EXPIRED_RE.search(card_name)) else "active"
                    found[key] = {
                        "code": token,
                        "reward": reward[:120],
                        "status": status,
                        "sourceUrl": card_url,
                        "snippet": f"[{list_name}] {card_name}"[:220],
                    }

        if card_desc:
            for item in extract_primary_candidates_from_text(card_desc):
                key = item["code"].casefold()
                if key not in found:
                    found[key] = {
                        "code": item["code"],
                        "reward": item["reward"][:120],
                        "status": "expired" if forced_expired else item["status"],
                        "sourceUrl": card_url,
                        "snippet": f"[{list_name} / {card_name}] {item['snippet']}"[:220],
                    }
            if card_is_codes:
                for raw_line in card_desc.splitlines():
                    line = raw_line.strip()
                    if not line or len(line) > 140:
                        continue
                    m = TRELLO_CARD_CODE_RE.match(line)
                    if not m:
                        continue
                    token = m.group(1).strip()
                    reward = (m.group(2) or "").strip().rstrip(")")
                    if not is_high_confidence_code(token):
                        continue
                    key = token.casefold()
                    if key not in found:
                        status = "expired" if (forced_expired or TRELLO_EXPIRED_RE.search(line)) else "active"
                        found[key] = {
                            "code": token,
                            "reward": reward[:120],
                            "status": status,
                            "sourceUrl": card_url,
                            "snippet": f"[{list_name} / {card_name}] {line}"[:220],
                        }

    return list(found.values())


def load_full_catalog(root: Path, previous_index: dict | None = None) -> list[dict]:
    """Dynamically load ALL games from games-catalog.json + registry-slugs.json + cached discoveries."""
    by_uid: dict[int, dict] = {}

    catalog_path = root / "config" / "games-catalog.json"
    if catalog_path.exists():
        for g in load_catalog(catalog_path):
            by_uid[int(g["universeId"])] = dict(g)

    registry_path = root / "data" / "registry-slugs.json"
    if registry_path.exists():
        reg = load_json(registry_path, {})
        if isinstance(reg, dict):
            for uid_str, slug in reg.items():
                try:
                    uid = int(uid_str)
                except (TypeError, ValueError):
                    continue
                if uid not in by_uid:
                    pretty_name = str(slug).replace("-", " ").title()
                    by_uid[uid] = {
                        "universeId": uid,
                        "placeId": 0,
                        "slug": str(slug),
                        "name": pretty_name,
                        "curated": False,
                    }

    if isinstance(previous_index, dict):
        for g in previous_index.get("games") or []:
            if not isinstance(g, dict) or not g.get("universeId"):
                continue
            uid = int(g["universeId"])
            if uid not in by_uid:
                by_uid[uid] = {
                    "universeId": uid,
                    "placeId": int(g.get("placeId") or 0),
                    "slug": str(g.get("slug") or ""),
                    "name": str(g.get("name") or ""),
                    "curated": False,
                }

    return list(by_uid.values())


def load_known_codes(root: Path) -> tuple[dict[str, set[str]], dict[int, set[str]]]:
    """Load existing known active/expired codes from data/codes.json & data/expired-codes.json."""
    by_slug: dict[str, set[str]] = {}
    by_uid: dict[int, set[str]] = {}

    codes_doc = load_json(root / "data" / "codes.json", {})
    for item in codes_doc.get("codes") or []:
        if not isinstance(item, dict) or not item.get("code"):
            continue
        code_key = normalize_code_key(item["code"])
        slug = str(item.get("gameSlug") or "").strip().casefold()
        if slug:
            by_slug.setdefault(slug, set()).add(code_key)
        if item.get("universeId"):
            by_uid.setdefault(int(item["universeId"]), set()).add(code_key)

    expired_doc = load_json(root / "data" / "expired-codes.json", {})
    games_map = expired_doc.get("games") or {}
    if isinstance(games_map, dict):
        for slug, entry in games_map.items():
            codes_list = entry.get("codes") if isinstance(entry, dict) else entry
            if not isinstance(codes_list, list):
                continue
            slug_key = str(slug).strip().casefold()
            bucket = by_slug.setdefault(slug_key, set())
            for c in codes_list:
                if isinstance(c, str) and c.strip():
                    bucket.add(normalize_code_key(c))
                elif isinstance(c, dict) and c.get("code"):
                    bucket.add(normalize_code_key(c["code"]))

    return by_slug, by_uid


def fetch_games_batched(
    client: Client,
    universe_ids: list[int],
    *,
    batch_size: int = 50,
    on_error: Callable[[str], None] = print,
) -> tuple[dict[int, dict], int]:
    """Fetch all games via Roblox Games Batch API with adaptive batch-size fallback."""
    rows: dict[int, dict] = {}
    requests_made = 0
    unique_ids = list(dict.fromkeys(int(uid) for uid in universe_ids if uid))
    if not unique_ids:
        return rows, 0

    current_batch = max(1, min(batch_size, 100))
    idx = 0
    while idx < len(unique_ids):
        batch = unique_ids[idx : idx + current_batch]
        url = GAMES_BATCH_URL.format(ids=",".join(str(uid) for uid in batch))
        try:
            payload = client.get_json(url)
            requests_made += 1
        except HttpError as exc:
            if exc.status == 400 and "Too many universe IDs" in exc.body and current_batch > 10:
                current_batch = max(10, current_batch // 2)
                on_error(f"Roblox rejected batch size; reducing to {current_batch}")
                continue
            on_error(f"games batch failed ({len(batch)} ids): {exc}")
            idx += len(batch)
            client.pause_between()
            continue
        except (TimeoutError, OSError, ValueError) as exc:
            on_error(f"games batch error ({len(batch)} ids): {exc}")
            idx += len(batch)
            client.pause_between()
            continue

        for row in payload.get("data") or []:
            if isinstance(row, dict) and row.get("id") is not None:
                rows[int(row["id"])] = row
        idx += len(batch)
        if idx < len(unique_ids):
            client.pause_between()

    return rows, requests_made


def _merge_unique(existing: list[str], additions: list[str]) -> list[str]:
    out = list(existing)
    seen = {item.casefold() for item in out}
    for item in additions:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def run_primary_sources_scan(
    root: Path,
    *,
    batch_size: int = 50,
    max_groups: int = 120,
    max_trello_boards: int = 60,
    max_runtime_seconds: float = 180.0,
    request_pause: float = 0.2,
    smoke: bool = False,
    client: Client | None = None,
    on_log: Callable[[str], None] = print,
) -> dict:
    """Execute the full primary-sources scan and write both JSON output files."""
    started = time.monotonic()
    now = utc_now()
    data_dir = root / "data"
    index_path = data_dir / "primary-sources-index.json"
    candidates_path = data_dir / "primary-source-candidates.json"

    prev_index = load_json(index_path, {})
    prev_games_by_uid: dict[int, dict] = {}
    for g in prev_index.get("games") or []:
        if isinstance(g, dict) and g.get("universeId"):
            prev_games_by_uid[int(g["universeId"])] = g
    prev_groups: dict[str, dict] = dict(prev_index.get("groupsCache") or {})
    prev_trello: dict[str, dict] = dict(prev_index.get("trelloBoards") or {})

    catalog = load_full_catalog(root, prev_index)
    if smoke:
        catalog = catalog[:25]
        max_groups = min(max_groups, 10)
        max_trello_boards = min(max_trello_boards, 5)

    known_by_slug, known_by_uid = load_known_codes(root)
    http_client = client or Client(pause=request_pause, timeout=15, max_retries=4)

    # 1) Roblox Games Batch API across ALL games
    universe_ids = [g["universeId"] for g in catalog]
    game_rows, batch_requests = fetch_games_batched(
        http_client, universe_ids, batch_size=batch_size, on_error=on_log
    )

    candidates_map: dict[tuple[int, str], dict] = {}
    games_state: dict[int, dict] = {}
    group_to_games: dict[int, list[int]] = {}

    def record_candidate(
        game_entry: dict,
        *,
        code: str,
        status: str,
        reward: str,
        source_type: str,
        source_url: str,
        snippet: str,
    ):
        uid = int(game_entry["universeId"])
        slug = str(game_entry["slug"]).casefold()
        code_key = normalize_code_key(code)
        if code_key in known_by_uid.get(uid, set()) or code_key in known_by_slug.get(slug, set()):
            return
        dedupe_key = (uid, code_key)
        if dedupe_key in candidates_map:
            return
        candidates_map[dedupe_key] = {
            "game": game_entry["name"],
            "slug": game_entry["slug"],
            "universeId": uid,
            "code": code,
            "status": status,
            "reward": reward,
            "sourceType": source_type,
            "sourceUrl": source_url,
            "snippet": snippet,
            "detectedAt": now,
            "playing": int(game_entry.get("playing") or 0),
            "gameUpdated": game_entry.get("updated") or "",
        }

    for g in catalog:
        uid = int(g["universeId"])
        prev = prev_games_by_uid.get(uid) or {}
        row = game_rows.get(uid) or {}
        creator = row.get("creator") or {}
        group_id = int(creator["id"]) if creator.get("type") == "Group" and creator.get("id") else prev.get("groupId")
        group_name = str(creator.get("name") or prev.get("groupName") or "")
        place_id = int(row.get("rootPlaceId") or g.get("placeId") or prev.get("placeId") or 0)
        name = str(row.get("name") or g.get("name") or prev.get("name") or g["slug"])
        playing = int(row.get("playing") if row else (prev.get("playing") or 0))
        updated = str(row.get("updated") or prev.get("updated") or "")
        desc = str(row.get("description") or "")

        links = extract_social_links(desc)
        entry = {
            "universeId": uid,
            "placeId": place_id,
            "slug": g["slug"],
            "name": name,
            "playing": playing,
            "updated": updated,
            "groupId": group_id,
            "groupName": group_name,
            "xHandles": _merge_unique(prev.get("xHandles") or [], links["xHandles"]),
            "youtubeChannels": _merge_unique(prev.get("youtubeChannels") or [], links["youtubeChannels"]),
            "discordInvites": _merge_unique(prev.get("discordInvites") or [], links["discordInvites"]),
            "trelloBoards": _merge_unique(prev.get("trelloBoards") or [], links["trelloBoards"]),
        }
        games_state[uid] = entry
        if group_id:
            group_to_games.setdefault(int(group_id), []).append(uid)

        if desc:
            source_url = f"https://www.roblox.com/games/{place_id}" if place_id else f"https://www.roblox.com/games/start?placeId={place_id}"
            for cand in extract_primary_candidates_from_text(desc):
                record_candidate(
                    entry,
                    code=cand["code"],
                    status=cand["status"],
                    reward=cand["reward"],
                    source_type="roblox_description",
                    source_url=source_url,
                    snippet=cand["snippet"],
                )

    # 2a) Roblox Groups Batch v2 API (up to 100 groups/request -> scans ALL group descriptions fast!)
    all_group_ids = list(group_to_games.keys())
    groups_v2_batches = 0
    groups_v2_fetched = 0
    for g_idx in range(0, len(all_group_ids), 100):
        if (time.monotonic() - started) > (max_runtime_seconds * 0.78):
            break
        g_batch = all_group_ids[g_idx : g_idx + 100]
        g_url = GROUPS_BATCH_V2_URL.format(ids=",".join(str(x) for x in g_batch))
        try:
            g_payload = http_client.get_json(g_url)
            groups_v2_batches += 1
        except (HttpError, TimeoutError, OSError, ValueError) as exc:
            on_log(f"groups v2 batch skipped ({len(g_batch)} ids): {exc}")
            http_client.pause_between()
            continue
        for grp in g_payload.get("data") or []:
            if not isinstance(grp, dict) or grp.get("id") is None:
                continue
            gid = int(grp["id"])
            groups_v2_fetched += 1
            grp_desc = str(grp.get("description") or "")
            if not grp_desc:
                continue
            grp_links = extract_social_links(grp_desc)
            desc_cands = extract_primary_candidates_from_text(grp_desc)
            cached = prev_groups.get(str(gid)) or {}
            prev_groups[str(gid)] = {
                "name": str(grp.get("name") or cached.get("name") or ""),
                "checkedAt": cached.get("checkedAt") or "",
                "descCheckedAt": now,
                "shoutUpdated": cached.get("shoutUpdated") or "",
                "shoutBody": cached.get("shoutBody") or "",
                "xHandles": _merge_unique(cached.get("xHandles") or [], grp_links["xHandles"]),
                "youtubeChannels": _merge_unique(cached.get("youtubeChannels") or [], grp_links["youtubeChannels"]),
                "discordInvites": _merge_unique(cached.get("discordInvites") or [], grp_links["discordInvites"]),
                "trelloBoards": _merge_unique(cached.get("trelloBoards") or [], grp_links["trelloBoards"]),
            }
            group_url = f"https://www.roblox.com/communities/{gid}"
            for uid in group_to_games.get(gid) or []:
                entry = games_state[uid]
                entry["xHandles"] = _merge_unique(entry["xHandles"], grp_links["xHandles"])
                entry["youtubeChannels"] = _merge_unique(entry["youtubeChannels"], grp_links["youtubeChannels"])
                entry["discordInvites"] = _merge_unique(entry["discordInvites"], grp_links["discordInvites"])
                entry["trelloBoards"] = _merge_unique(entry["trelloBoards"], grp_links["trelloBoards"])
                for cand in desc_cands:
                    record_candidate(
                        entry,
                        code=cand["code"],
                        status=cand["status"],
                        reward=cand["reward"],
                        source_type="roblox_group_shout",
                        source_url=group_url,
                        snippet=cand["snippet"],
                    )
        http_client.pause_between()

    # 2b) Roblox Groups v1 Shout API (prioritized by active players + staleness, low retry to avoid 429 stall)
    shout_client = Client(pause=max(request_pause, 0.35), timeout=10, max_retries=2)
    def group_priority(gid: int) -> tuple:
        uids = group_to_games.get(gid) or []
        max_playing = max((games_state[u]["playing"] for u in uids), default=0)
        max_updated = max((games_state[u]["updated"] for u in uids), default="")
        cached = prev_groups.get(str(gid)) or {}
        never_checked = 0 if not cached.get("checkedAt") else 1
        top_tier = 0 if max_playing >= 500 else 1
        return (top_tier, never_checked, -max_playing, cached.get("checkedAt") or "", max_updated)

    sorted_group_ids = sorted(group_to_games.keys(), key=group_priority)
    groups_checked = 0
    shouts_with_text = 0

    for gid in sorted_group_ids:
        if groups_checked >= max_groups:
            break
        if (time.monotonic() - started) > (max_runtime_seconds * 0.90):
            break
        url = GROUP_DETAIL_URL.format(group_id=gid)
        try:
            grp = shout_client.get_json(url)
            groups_checked += 1
        except (HttpError, TimeoutError, OSError, ValueError) as exc:
            on_log(f"group {gid} skipped: {exc}")
            if isinstance(exc, HttpError) and exc.status == 429:
                break
            shout_client.pause_between()
            continue

        shout = grp.get("shout") if isinstance(grp.get("shout"), dict) else {}
        shout_body = str((shout or {}).get("body") or "").strip()
        shout_updated = str((shout or {}).get("updated") or "")
        grp_desc = str(grp.get("description") or "")
        if shout_body:
            shouts_with_text += 1

        grp_links = extract_social_links(f"{grp_desc}\n{shout_body}")
        prev_groups[str(gid)] = {
            "name": str(grp.get("name") or ""),
            "checkedAt": now,
            "shoutUpdated": shout_updated,
            "shoutBody": shout_body[:240],
            "xHandles": grp_links["xHandles"],
            "youtubeChannels": grp_links["youtubeChannels"],
            "discordInvites": grp_links["discordInvites"],
            "trelloBoards": grp_links["trelloBoards"],
        }

        group_url = f"https://www.roblox.com/communities/{gid}"
        shout_cands = extract_primary_candidates_from_text(shout_body)
        desc_cands = extract_primary_candidates_from_text(grp_desc)
        for uid in group_to_games.get(gid) or []:
            entry = games_state[uid]
            entry["xHandles"] = _merge_unique(entry["xHandles"], grp_links["xHandles"])
            entry["youtubeChannels"] = _merge_unique(entry["youtubeChannels"], grp_links["youtubeChannels"])
            entry["discordInvites"] = _merge_unique(entry["discordInvites"], grp_links["discordInvites"])
            entry["trelloBoards"] = _merge_unique(entry["trelloBoards"], grp_links["trelloBoards"])
            for cand in shout_cands:
                record_candidate(
                    entry,
                    code=cand["code"],
                    status=cand["status"],
                    reward=cand["reward"],
                    source_type="roblox_group_shout",
                    source_url=group_url,
                    snippet=cand["snippet"],
                )
            for cand in desc_cands:
                record_candidate(
                    entry,
                    code=cand["code"],
                    status=cand["status"],
                    reward=cand["reward"],
                    source_type="roblox_group_shout",
                    source_url=group_url,
                    snippet=cand["snippet"],
                )
        http_client.pause_between()

    for gid, uids in group_to_games.items():
        cached = prev_groups.get(str(gid))
        if not cached:
            continue
        for uid in uids:
            entry = games_state[uid]
            entry["xHandles"] = _merge_unique(entry["xHandles"], cached.get("xHandles") or [])
            entry["youtubeChannels"] = _merge_unique(entry["youtubeChannels"], cached.get("youtubeChannels") or [])
            entry["discordInvites"] = _merge_unique(entry["discordInvites"], cached.get("discordInvites") or [])
            entry["trelloBoards"] = _merge_unique(entry["trelloBoards"], cached.get("trelloBoards") or [])

    # 3) Public Trello JSON API for all discovered Trello boards
    board_to_uids: dict[str, list[int]] = {}
    for uid, entry in games_state.items():
        for b_url in entry.get("trelloBoards") or []:
            m = TRELLO_URL_RE.match(b_url)
            if m:
                board_to_uids.setdefault(m.group(1), []).append(uid)

    trello_checked = 0
    trello_public_ok = 0
    for board_id, uids in board_to_uids.items():
        if trello_checked >= max_trello_boards:
            break
        if (time.monotonic() - started) > (max_runtime_seconds * 0.98):
            break
        prev_b = prev_trello.get(board_id) or {}
        if prev_b.get("private") and prev_b.get("checkedAt"):
            continue
        json_url = TRELLO_BOARD_JSON_URL.format(board_id=board_id)
        try:
            board_json = http_client.get_json(json_url)
            trello_checked += 1
        except HttpError as exc:
            trello_checked += 1
            if exc.status in (401, 403, 404):
                prev_trello[board_id] = {
                    "url": f"https://trello.com/b/{board_id}",
                    "checkedAt": now,
                    "private": True,
                    "status": exc.status,
                    "gameSlugs": [games_state[u]["slug"] for u in uids[:5]],
                }
            else:
                on_log(f"trello {board_id} error: {exc}")
            http_client.pause_between()
            continue
        except (TimeoutError, OSError, ValueError) as exc:
            on_log(f"trello {board_id} skipped: {exc}")
            http_client.pause_between()
            continue

        trello_public_ok += 1
        t_cands = extract_codes_from_trello_board(board_json)
        prev_trello[board_id] = {
            "url": f"https://trello.com/b/{board_id}",
            "name": str(board_json.get("name") or ""),
            "checkedAt": now,
            "private": False,
            "codesSpotted": len(t_cands),
            "gameSlugs": [games_state[u]["slug"] for u in uids[:5]],
        }
        for uid in uids:
            entry = games_state[uid]
            for cand in t_cands:
                record_candidate(
                    entry,
                    code=cand["code"],
                    status=cand["status"],
                    reward=cand["reward"],
                    source_type="trello_json",
                    source_url=cand["sourceUrl"],
                    snippet=cand["snippet"],
                )
        http_client.pause_between()

    sorted_games = sorted(
        games_state.values(),
        key=lambda item: (-int(item.get("playing") or 0), item.get("updated") or "", item["slug"]),
    )

    x_ranked: dict[str, dict] = {}
    yt_ranked: dict[str, dict] = {}
    all_discord: set[str] = set()
    all_trello: set[str] = set()

    for entry in sorted_games:
        for h in entry["xHandles"]:
            key = h.casefold()
            if key not in x_ranked:
                x_ranked[key] = {
                    "handle": h,
                    "topGame": entry["name"],
                    "topSlug": entry["slug"],
                    "playing": entry["playing"],
                    "updated": entry["updated"],
                    "games": [entry["slug"]],
                }
            elif entry["slug"] not in x_ranked[key]["games"]:
                x_ranked[key]["games"].append(entry["slug"])
        for y in entry["youtubeChannels"]:
            key = y.casefold()
            if key not in yt_ranked:
                yt_ranked[key] = {
                    "channelUrl": y,
                    "topGame": entry["name"],
                    "topSlug": entry["slug"],
                    "playing": entry["playing"],
                    "updated": entry["updated"],
                    "games": [entry["slug"]],
                }
            elif entry["slug"] not in yt_ranked[key]["games"]:
                yt_ranked[key]["games"].append(entry["slug"])
        all_discord.update(d.casefold() for d in entry["discordInvites"])
        all_trello.update(t.casefold() for t in entry["trelloBoards"])

    elapsed = round(time.monotonic() - started, 2)
    stats = {
        "totalCatalogGames": len(catalog),
        "gamesFetchedLive": len(game_rows),
        "batchRequests": batch_requests,
        "uniqueGroupsTotal": len(group_to_games),
        "groupsV2Batches": groups_v2_batches,
        "groupsV2Fetched": groups_v2_fetched,
        "groupsCheckedThisRun": groups_checked,
        "groupsCachedTotal": len(prev_groups),
        "shoutsWithTextThisRun": shouts_with_text,
        "discoveredXHandles": len(x_ranked),
        "discoveredYouTubeChannels": len(yt_ranked),
        "discoveredDiscordInvites": len(all_discord),
        "discoveredTrelloBoards": len(all_trello),
        "trelloBoardsCheckedThisRun": trello_checked,
        "trelloPublicBoardsOk": trello_public_ok,
        "newCandidatesSpotted": len(candidates_map),
        "elapsedSeconds": elapsed,
    }

    index_doc = {
        "generatedAt": now,
        "stats": stats,
        "topDeveloperXHandles": list(x_ranked.values()),
        "topDeveloperYouTube": list(yt_ranked.values()),
        "trelloBoards": prev_trello,
        "groupsCache": prev_groups,
        "games": sorted_games,
    }

    sorted_candidates = sorted(
        candidates_map.values(),
        key=lambda c: (-int(c.get("playing") or 0), c["sourceType"], c["slug"], c["code"]),
    )
    existing_codes_doc = load_json(data_dir / "codes.json", {"codes": []})
    review_state_doc = load_json(data_dir / "candidate-review-state.json", {})
    rejected_keys = set((review_state_doc.get("rejected") or {}).keys()) if isinstance(review_state_doc, dict) else set()
    prev_cand_doc = load_json(candidates_path, {})
    prev_cand_meta: dict[tuple[int, str], dict] = {}
    for prev_c in (prev_cand_doc.get("candidates") or []) if isinstance(prev_cand_doc, dict) else []:
        if isinstance(prev_c, dict) and prev_c.get("code"):
            pk = (int(prev_c.get("universeId") or 0), normalize_code_key(str(prev_c["code"])))
            prev_cand_meta[pk] = prev_c

    filtered_sorted: list[dict] = []
    for cand in sorted_candidates:
        uid_i = int(cand.get("universeId") or 0)
        ck = normalize_code_key(str(cand.get("code") or ""))
        if f"{uid_i}:{ck}" in rejected_keys:
            continue
        prev_c = prev_cand_meta.get((uid_i, ck))
        if prev_c:
            cand = dict(cand)
            cand["firstSeenAt"] = prev_c.get("firstSeenAt") or prev_c.get("detectedAt") or cand.get("detectedAt")
            if prev_c.get("reviewReason"):
                cand["reviewReason"] = prev_c["reviewReason"]
            if prev_c.get("lastReviewedAt"):
                cand["lastReviewedAt"] = prev_c["lastReviewedAt"]
        filtered_sorted.append(cand)

    auto_promoted_found, review_candidates = split_primary_candidates(
        filtered_sorted,
        existing_codes_doc.get("codes") or [],
    )
    stats["autoPromotedCount"] = len(auto_promoted_found)
    stats["reviewCandidatesCount"] = len(review_candidates)
    stats["autoPromotedFound"] = auto_promoted_found

    candidates_doc = {
        "generatedAt": now,
        "count": len(review_candidates),
        "autoPromotedCount": len(auto_promoted_found),
        "candidates": review_candidates,
    }

    wrote_index = write_json_if_semantic_change(index_path, index_doc)
    wrote_candidates = write_json_if_semantic_change(candidates_path, candidates_doc)
    stats["wroteIndex"] = wrote_index
    stats["wroteCandidates"] = wrote_candidates
    stats["checkedUniverseIds"] = sorted(game_rows.keys())
    return stats
