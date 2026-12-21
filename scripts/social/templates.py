"""Text-Vorlagen für Social-Media-Posts von rbxcodes.online (Python 3.11, nur stdlib)."""

from __future__ import annotations

import json
import re
import zlib

import os
DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai-templates.json")
X_LIMIT, X_LINK_LENGTH = 280, 23

_cache: dict[str, dict] = {}

_PLACEHOLDER = re.compile(r"\{(game|month|count|link)\}")
_HASHTAG = re.compile(r"(?<![\w/&])#[\w{}]+")
_URL = re.compile(r"https?://[!-~]+")
# Japanisch/Chinesisch hat keine Leerzeichen: jedes Zeichen ist eine Wortgrenze.
_CJK = "\u3000-\u30ff\u3400-\u9fff\uff00-\uffef"

_FALLBACK_REPLIES = {  # (mit Link, ohne Link)
    "en": ("You can find the {game} codes here: {link}", "Thanks for asking about {game}!"),
    "de": ("Die {game}-Codes findest du hier: {link}", "Danke für deine Frage zu {game}!"),
    "es": ("Aquí tienes los códigos de {game}: {link}", "¡Gracias por preguntar por {game}!"),
    "fr": ("Les codes {game} sont ici : {link}", "Merci pour ta question sur {game}!"),
    "pt": ("Os códigos de {game} estão aqui: {link}", "Obrigado por perguntar sobre {game}!"),
    "ja": ("{game}のコードはこちら {link}", "{game}について聞いてくれてありがとう！"),
}
_FALLBACK_X = {
    "new_codes": "Check out the latest {game} codes.",
    "tips": "Tip: redeem {game} codes early, before they expire.",
    "questions": "Which {game} reward do you want next?",
}


def load_templates(path: str = DEFAULT_PATH) -> dict:
    """Lädt die Vorlagen einmal pro Pfad und hält sie im Cache."""
    key = str(path)
    if key not in _cache:
        with open(key, encoding="utf-8") as handle:
            _cache[key] = json.load(handle)
    return _cache[key]


def _index(seed, size: int) -> int:
    return zlib.crc32(str(seed).encode("utf-8")) % size


def _values(game, month=None, count=None, link=None) -> dict[str, str]:
    """Bereinigt die Werte. Fehlende Werte sind nicht im Ergebnis enthalten."""
    def clean(value) -> str:
        return " ".join(str(value or "").split())

    values = {"game": clean(game).replace("{", "").replace("}", "") or "Roblox"}
    if month := clean(month).replace("{", "").replace("}", ""):
        values["month"] = month
    if count is not None and clean(count) not in ("", "0"):
        values["count"] = clean(count).replace("{", "").replace("}", "")
    if link := clean(link).replace(" ", "%20").replace("{", "%7B").replace("}", "%7D"):
        values["link"] = link
    return values


def _usable(template, values: dict) -> bool:
    if not isinstance(template, str) or not template.strip():
        return False
    if any(name not in values for name in _PLACEHOLDER.findall(template)):
        return False
    # Unbekannte Platzhalter oder lose Klammern (Tippfehler) aussortieren.
    return not re.search(r"[{}]", _PLACEHOLDER.sub("", template))


def _choose(templates, values: dict, seed) -> str | None:
    usable = [t for t in templates or [] if _usable(t, values)]
    return usable[_index(seed, len(usable))] if usable else None


def _tidy(text: str, french: bool) -> str:
    """Räumt Leerzeichen auf. Läuft vor dem Ausfüllen, Werte bleiben unverändert."""
    spaces = r"[^\S\n\u00a0\u202f]" if french else r"[^\S\n]"
    text = re.sub(f"{spaces}+", " ", text)
    marks = ",.;!、。！" if french else ",.;:!?、。！？"
    text = re.sub(rf"\s+(?=[{marks}]+(?![\w()]))", "", text)
    return "\n".join(line.strip(" ") for line in text.split("\n") if line.strip())


def _limit_hashtags(text: str, maximum: int = 5) -> str:
    seen = 0

    def keep(match: re.Match) -> str:
        nonlocal seen
        seen += 1
        return match.group() if seen <= maximum else ""

    return _HASHTAG.sub(keep, text)


def _x_length(text: str, link: str | None = None) -> int:
    """Zählt wie X: Link = 23, CJK und Emojis = 2 (bei Emoji-Folgen eher zu streng)."""
    links = 0
    if link:
        links = text.count(link)
        text = text.replace(link, "")
    text, others = _URL.subn("", text)
    light = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
    chars = sum(1 if any(a <= ord(c) <= b for a, b in light) else 2 for c in text)
    return chars + X_LINK_LENGTH * (links + others)


def _truncate(text: str, limit: int, protected: list[str], length) -> str:
    """Entfernt Wörter von hinten. Geschützte Teile (Spiel, Link) bleiben ganz."""
    if length(text) <= limit:
        return text
    keep = "|".join(map(re.escape, sorted(filter(None, protected), key=len, reverse=True)))
    pattern = rf"(\s*)(?:({keep})|([{_CJK}]|(?:(?!{keep})[^\s{_CJK}])+))"
    # Jeder Token: [Abstand davor, Text, geschützt]
    tokens = [[sep, kept or word, bool(kept)] for sep, kept, word in re.findall(pattern, text)]

    def join() -> str:
        return "".join(sep + word for sep, word, _ in tokens).strip()

    while length(join()) > limit:
        index = next((i for i in range(len(tokens) - 1, -1, -1) if not tokens[i][2]), None)
        if index is None:  # nur noch Geschütztes: höchstens Wiederholungen streichen
            words = [t[1] for t in tokens]
            index = next((i for i in range(len(words) - 1, 0, -1) if words[i] in words[:i]), None)
            if index is None:
                raise ValueError(f"Spielname/Link passen nicht in {limit} Zeichen")
        sep = tokens.pop(index)[0]
        if index < len(tokens) and "\n" in sep:
            tokens[index][0] = "\n"
        elif 0 < index < len(tokens) and not tokens[index][0]:
            if tokens[index][2] and tokens[index - 1][2]:
                tokens[index][0] = " "
    # Lose Trennzeichen am Ende entfernen.
    return re.sub(r"(?:\s*[-–—:,;/|&(])+$", "", join())


def _render(template: str, values: dict, limit: int | None = None,
            x: bool = False, french: bool = False) -> str:
    game = values["game"]
    tag = re.sub(r"\W", "", game)
    # In Hashtags den Spielnamen ohne Leerzeichen einsetzen.
    template = _HASHTAG.sub(lambda m: m.group().replace("{game}", tag), template)
    text = _PLACEHOLDER.sub(lambda m: values[m.group(1)], _tidy(template, french))
    if limit is None:
        return text
    link = values.get("link")
    length = (lambda t: _x_length(t, link)) if x else len
    protected = [game, link or ""]
    if f"#{tag}" in text:
        protected.append(f"#{tag}")
    return _truncate(text, limit, protected, length)


def pick_pinterest(game, month, link, seed) -> tuple[str, str]:
    values = _values(game, month=month, link=link)
    entries = load_templates().get("pinterest", [])
    usable = [e for e in entries if _usable(e.get("title"), values)]
    entry = usable[_index(seed, len(usable))] if usable else {}
    title = entry.get("title") or "{game} Codes"
    description = entry.get("description")
    if not _usable(description, values):
        description = _choose([e.get("description") for e in entries], values, seed)
    if not description:
        description = "Find {game} codes and free rewards."
        if "link" in values:
            description += " {link}"
    return _render(title, values, 100), _render(description, values, 500)


def pick_short_description(game, month, count, seed) -> str:
    values = _values(game, month=month, count=count)
    template = _choose(load_templates().get("short_descriptions"), values, seed)
    return _render(template or "{game} codes and free rewards.", values, 5000)


def pick_short_hook(game, month, count, seed) -> str:
    values = _values(game, month=month, count=count)
    template = _choose(load_templates().get("short_hooks"), values, seed)
    return _render(template or "Looking for {game} codes?", values)


def pick_caption(game, month, count, seed) -> str:
    values = _values(game, month=month, count=count)
    template = _choose(load_templates().get("captions"), values, seed)
    template = template or "Looking for {game} codes? / #roblox #robloxcodes"
    template = re.sub(r"\s+/\s+", "\n", template)
    return _render(_limit_hashtags(template), values)


def pick_x_post(kind, game, count, link, seed) -> str:
    if kind not in _FALLBACK_X:
        raise ValueError(f"Unbekannter kind: {kind!r}")
    values = _values(game, count=count, link=link)
    template = _choose(load_templates().get("x_posts", {}).get(kind), values, seed)
    if not template:
        template = _FALLBACK_X[kind]
        if kind == "new_codes" and "link" in values:
            template += " {link}"
    return _render(template, values, X_LIMIT, x=True)


def pick_x_reply(lang, game, link, seed) -> str:
    lang = str(lang or "").lower().replace("_", "-").split("-")[0]
    if lang not in _FALLBACK_REPLIES:
        lang = "en"
    values = _values(game, link=link)
    template = _choose(load_templates().get("x_replies", {}).get(lang), values, seed)
    if not template:
        template = _FALLBACK_REPLIES[lang][0 if "link" in values else 1]
    return _render(template, values, X_LIMIT, x=True, french=lang == "fr")


if __name__ == "__main__":
    long_text = "word " * 200
    _cache[DEFAULT_PATH] = {
        "pinterest": [
            {"title": "{game} Codes {month} - Claim Free Rewards Before They Expire",
             "description": ""},
            {"title": "All {game} codes " + long_text,
             "description": long_text + "{game} {link}"},
        ],
        "short_descriptions": ["{count} codes for {game} in {month}"],
        "short_hooks": ["Stop scrolling , {game} has {count} codes !", "Play {game}? {oops}"],
        "captions": ["{game}  codes / #a #b #c #d #e #f #{game}"],
        "x_posts": {
            "new_codes": ["{game}: {count} new codes. " + long_text + "Grab them: {link}"],
            "tips": ["{month} tip for {game}"],
            "questions": [],
        },
        "x_replies": {"en": ["Here you go : {link}"], "fr": ["Des codes {game} ? Voici : {link}"],
                      "ja": ["{game}の" + "コード" * 100 + " {link}"]},
    }
    game, link = "Blox Fruits", "https://rbxcodes.online/blox-fruits/" + "x" * 80

    def check(text: str) -> None:
        assert not re.search(r"\{[^}]*\}", text), text
        assert "  " not in text, text

    for number in range(20):
        seed = f"blox-fruits-{number}"
        for count, month, url in ((5, "December", link), (None, None, None)):
            calls = [
                lambda: pick_pinterest(game, month, url, seed),
                lambda: pick_short_description(game, month, count, seed),
                lambda: pick_short_hook(game, month, count, seed),
                lambda: pick_caption(game, month, count, seed),
                *[lambda k=k: pick_x_post(k, game, count, url, seed) for k in _FALLBACK_X],
                *[lambda g=g: pick_x_reply(g, game, url, seed)
                  for g in (*_FALLBACK_REPLIES, "xx")],
            ]
            for call in calls:
                result = call()
                assert result == call()  # Regel 1: deterministisch
                for part in result if isinstance(result, tuple) else (result,):
                    check(part)  # Regel 2

            title, description = pick_pinterest(game, month, url, seed)  # Regel 3
            assert len(title) <= 100 and len(description) <= 500 and game in title
            for kind in _FALLBACK_X:
                assert _x_length(pick_x_post(kind, game, count, url, seed), url) <= X_LIMIT
            for lang in _FALLBACK_REPLIES:
                assert _x_length(pick_x_reply(lang, game, url, seed), url) <= X_LIMIT
            assert len(pick_short_description(game, month, count, seed)) <= 5000
            assert len(_HASHTAG.findall(pick_caption(game, month, count, seed))) <= 5

        assert pick_x_post("new_codes", game, 5, link, seed).endswith(link)
        assert game in pick_x_post("new_codes", game, 5, link, seed)

    assert _index("abc", 7) == zlib.crc32(b"abc") % 7
    assert pick_short_hook(game, None, 3, "s") == "Stop scrolling, Blox Fruits has 3 codes!"
    assert pick_x_reply("fr", game, "u", "s") == "Des codes Blox Fruits ? Voici : u"
    assert "\n" in pick_caption(game, "May", 1, "s")
    print("Selbsttest bestanden.")
