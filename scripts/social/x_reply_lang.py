"""Mehrsprachige Antwort-Vorschläge für X-Posts (rbxcodes.online).

Nur Standardbibliothek. Das Modul erzeugt ausschließlich Texte, es postet nie.
Selbsttest: python x_reply_lang.py
"""
from __future__ import annotations

import re

LANGS = ("en", "de", "es", "fr", "pt", "ja")
TWEET_FIELDS = "created_at,author_id,public_metrics,lang"

MAX_QUERY_LEN = 512
MAX_QUERIES = 12
MAX_REPLY_LEN = 260
X_WEIGHTED_LIMIT = 280  # X zählt Japanisch und Emojis doppelt

_SEARCH_WORDS = {
    "en": ("code", "codes"),
    "de": ("Code", "Codes"),
    "es": ("código", "códigos", "codes"),
    "fr": ("code", "codes"),
    "pt": ("código", "códigos", "codes"),
    "ja": ("コード",),
}
# Namen, die auch Alltagswörter sind: nur zusammen mit "Roblox" suchen
_AMBIGUOUS = {"fisch", "rivals"}


def _game_term(name: str) -> str:
    clean = " ".join(name.replace('"', " ").split())
    if clean.lower() in _AMBIGUOUS:
        return f'(Roblox "{clean}")'
    return f'"{clean}"'


def _make_query(terms: list[str], lang: str) -> str:
    words = " OR ".join(_SEARCH_WORDS[lang])
    return f"({' OR '.join(terms)}) ({words}) -is:retweet -is:reply lang:{lang}"


def _chunk(terms: list[str], lang: str) -> list[str]:
    """Spiele auf möglichst 2 Queries verteilen, bei Überlänge auf mehr."""
    if not terms:
        return []
    size = (len(terms) + 1) // 2
    queries: list[str] = []
    current: list[str] = []
    for term in terms:
        if len(_make_query([term], lang)) > MAX_QUERY_LEN:
            continue  # einzelner Name ist zu lang
        if current and (len(current) >= size
                        or len(_make_query(current + [term], lang)) > MAX_QUERY_LEN):
            queries.append(_make_query(current, lang))
            current = []
        current.append(term)
    if current:
        queries.append(_make_query(current, lang))
    return queries


def build_queries(game_names: list[str]) -> list[str]:
    """Max. 12 Queries. Reihenfolge: Englisch zuerst.

    Passen nicht alle Spiele hinein, fallen die hinteren der Liste weg.
    Die wichtigsten Spiele also zuerst übergeben.
    """
    terms = list(dict.fromkeys(_game_term(n) for n in game_names if n.replace('"', "").strip()))
    per_lang = {lang: _chunk(terms, lang) for lang in LANGS}
    # Jede Sprache bekommt zuerst eine Query, erst danach die weiteren
    picked: list[tuple[int, int, str]] = []
    rounds = max((len(q) for q in per_lang.values()), default=0)
    for r in range(rounds):
        for i, lang in enumerate(LANGS):
            if r < len(per_lang[lang]) and len(picked) < MAX_QUERIES:
                picked.append((i, r, per_lang[lang][r]))
    return [q for _, _, q in sorted(picked)]


# --- Spracherkennung --------------------------------------------------------

_KANA = re.compile(r"[\u3040-\u30ff\uff66-\uff9f]")
_NOISE = re.compile(r"https?://\S+|[@#]\w+")
_MARKERS = {
    "en": {"the", "anyone", "any", "you", "is", "does", "what", "this", "have", "got", "please", "for", "need"},
    "de": {"jemand", "hat", "habt", "ich", "gibt", "bitte", "der", "die", "das", "ist", "und", "nicht", "für",
           "wann", "neue", "neuen", "kennt", "noch", "auf", "mit", "brauche", "suche"},
    "es": {"alguien", "ya", "la", "lo", "salió", "hoy", "tiene", "tienen", "tienes", "hay", "el", "los", "un", "para", "juego", "nuevo", "nuevos",
           "cuando", "cuándo", "pásenme", "pasen", "necesito", "busco", "qué", "está", "en", "del", "muy"},
    "fr": {"quelqu'un", "la", "nouvelle", "nouveau", "jour", "vais", "toute", "qui", "des", "les", "une", "est", "je", "pas", "sur", "svp", "jeu", "nouveaux",
           "vous", "avez", "cherche", "trop", "cette", "quand", "le", "ça"},
    "pt": {"alguém", "tem", "têm", "você", "vocês", "não", "jogo", "uma", "um", "novo", "novos", "quando",
           "preciso", "manda", "mandem", "pra", "esse", "essa", "muito", "no", "do", "tá"},
}


def detect_lang(tweet: dict) -> str:
    lang = (tweet.get("lang") or "").lower()
    if lang in LANGS:
        return lang
    text = _NOISE.sub(" ", tweet.get("text") or "").lower().replace("’", "'")
    if _KANA.search(text):
        return "ja"
    words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text)
    scores = {code: sum(w in markers for w in words) for code, markers in _MARKERS.items()}
    if "¿" in text or "¡" in text:
        scores["es"] += 2
    best = max(scores.values())
    if best == 0 or scores["en"] == best:
        return "en"
    return max(scores, key=scores.get)


# --- Code-Fragen ------------------------------------------------------------

_CODE_ASK = {
    "en": r"\b(any\s+(?:[\w\']+\s+){0,4}codes?|need\s+a?\s*code|got\s+any\s+codes?|working\s+codes?|new\s+codes?\?|"
          r"looking\s+for\s+.*codes?|anyone\s+have\s+.*codes?|drop\s+.*codes?)\b",
    "de": r"\b(hat\s+(jemand|wer|einer)\b.{0,40}codes?|habt\s+ihr\b.{0,40}codes?|kennt\s+(jemand|wer)\b.{0,40}codes?|"
          r"gibt(\s+es|'?s)\b.{0,40}codes?|(brauche|suche)\b.{0,40}codes?|neue[nr]?\s+codes?\s*\?|"
          r"funktionierende[nr]?\s+codes?|codes?\s+bitte)",
    "es": r"\b((alguien|quién|quien)\s+(tiene|sabe|pasa)\b.{0,40}(códigos?|codigos?|codes?)\b|"
          r"(tienen|tienes|hay|necesito|busco|pasen|pásenme|pasenme)\b.{0,40}(códigos?|codigos?|codes?)\b|"
          r"(códigos?|codigos?)\s+nuevos?\s*\?|(códigos?|codigos?)\s+por\s+fa(vor)?)",
    "fr": r"\b(quelqu['’]un\s+(a|aurait|connaît|connait)\b.{0,40}codes?\b|qui\s+a\b.{0,40}codes?\b|"
          r"(vous\s+avez|avez[- ]vous|y\s*a[- ]?t[- ]il|il\s+y\s+a)\b.{0,40}codes?\b|"
          r"(je\s+cherche|besoin\s+d['’e]|donnez)\b.{0,40}codes?\b|nouveaux\s+codes?\s*\?|codes?\s+svp)",
    "pt": r"\b((alguém|alguem|quem)\s+(tem|sabe|manda)\b.{0,40}(códigos?|codigos?|codes?)\b|"
          r"(vocês\s+têm|tem\s+algum|tem|preciso\s+de|procuro|mandem|manda)\b.{0,40}(códigos?|codigos?|codes?)\b|"
          r"(códigos?|codigos?)\s+novos?\s*\?|(códigos?|codigos?)\s+pfv?r?)",
    "ja": r"コード.{0,15}(ある|あり|ない|無い|教え|おしえ|ください|下さい|欲し|ほし|知って|募集)|"
          r"(誰か|だれか).{0,30}コード|(新しい|最新の?)コード.{0,6}[?？]",
}
_CODE_ASK_RE = {lang: re.compile(p, re.IGNORECASE) for lang, p in _CODE_ASK.items()}


def code_ask_regex(lang: str) -> re.Pattern:
    return _CODE_ASK_RE.get(lang, _CODE_ASK_RE["en"])


# --- Antworten --------------------------------------------------------------

_DIRECT = {
    "en": "Try {codes} — working in {game} right now! Redeem in the in-game codes menu 🎁",
    "de": "Probier mal {codes} — funktioniert gerade in {game}! Einfach im Code-Menü im Spiel einlösen 🎁",
    "es": "Prueba {codes}: ¡funciona ahora mismo en {game}! Canjéalo en el menú de códigos del juego 🎁",
    "fr": "Essaie {codes} : ça marche sur {game} en ce moment ! À activer dans le menu des codes du jeu 🎁",
    "pt": "Testa {codes}: está funcionando agora em {game}! É só resgatar no menu de códigos do jogo 🎁",
    "ja": "{codes} を試してみて！今 {game} で使えるよ。ゲーム内のコードメニューで入力してね🎁",
}

# Reihenfolge je Sprache entspricht den Vorlagen 1 bis 10
_TEMPLATES = {
    "en": (
        "Love this update! The new map looks insane 🔥 Has anyone found the secret area yet?",
        "Quick tip for new players: save your first rewards for upgrades, it pays off way more later 👍",
        "This game is so underrated. The community here is awesome!",
        "Congrats to the devs! You can tell a lot of work went into this ❤️",
        "Does this work on mobile too? Asking for a friend who plays on tablet 😄",
        "Pro tip: check the in-game settings menu. There's a redeem button for codes at the top.",
        "That trailer is clean 🎬 Which feature are you most excited about?",
        "I've been playing since the early days and this is my favorite update so far!",
        "Anyone else grinding this event? What's your best strategy for the final stage?",
        "Fun fact: you can usually redeem codes in the game's menu once per account. Always worth checking for new ones 🎁",
    ),
    "de": (
        "Richtig starkes Update! Die neue Map sieht krass aus 🔥 Hat schon jemand den geheimen Bereich gefunden?",
        "Kleiner Tipp für Neue: Spart eure ersten Belohnungen für Upgrades, das lohnt sich später viel mehr 👍",
        "Das Spiel ist so unterschätzt. Die Community hier ist mega!",
        "Glückwunsch an die Devs! Man merkt, wie viel Arbeit da drinsteckt ❤️",
        "Geht das auch auf dem Handy? Frage für einen Freund, der auf dem Tablet spielt 😄",
        "Tipp: Schau mal ins Einstellungsmenü im Spiel. Oben gibt es einen Button zum Einlösen von Codes.",
        "Der Trailer sieht echt sauber aus 🎬 Auf welches Feature freust du dich am meisten?",
        "Ich spiele seit den Anfängen und das ist bisher mein Lieblingsupdate!",
        "Grindet noch wer das Event? Was ist eure beste Strategie für die letzte Stufe?",
        "Gut zu wissen: Codes kann man meist im Spielmenü einmal pro Account einlösen. Nach neuen zu schauen lohnt sich immer 🎁",
    ),
    "es": (
        "¡Me encanta esta actualización! El mapa nuevo se ve increíble 🔥 ¿Alguien ya encontró la zona secreta?",
        "Consejo para nuevos: guarden sus primeras recompensas para mejoras, después rinde muchísimo más 👍",
        "Este juego está muy infravalorado. ¡La comunidad es genial!",
        "¡Felicidades a los devs! Se nota que hay mucho trabajo detrás ❤️",
        "¿Esto funciona también en el móvil? Pregunto por un amigo que juega en tablet 😄",
        "Truco: mira el menú de ajustes del juego. Arriba hay un botón para canjear códigos.",
        "Qué buen tráiler 🎬 ¿Qué novedad te hace más ilusión?",
        "Juego desde el principio y esta es mi actualización favorita hasta ahora.",
        "¿Alguien más está farmeando este evento? ¿Cuál es su mejor estrategia para la fase final?",
        "Dato curioso: los códigos normalmente se canjean en el menú del juego, una vez por cuenta. Siempre vale la pena buscar nuevos 🎁",
    ),
    "fr": (
        "Trop bien cette mise à jour ! La nouvelle map a l'air folle 🔥 Quelqu'un a déjà trouvé la zone secrète ?",
        "Petit conseil aux nouveaux : gardez vos premières récompenses pour les améliorations, c'est bien plus rentable après 👍",
        "Ce jeu est tellement sous-estimé. La communauté est géniale !",
        "Bravo aux devs ! On voit qu'il y a beaucoup de travail derrière ❤️",
        "Ça marche aussi sur mobile ? Je demande pour un ami qui joue sur tablette 😄",
        "Astuce : regarde dans le menu des paramètres du jeu. Il y a un bouton en haut pour activer les codes.",
        "Super propre ce trailer 🎬 Quelle nouveauté vous attendez le plus ?",
        "Je joue depuis le début et c'est ma mise à jour préférée jusqu'ici !",
        "D'autres sont en train de farmer cet event ? C'est quoi votre meilleure stratégie pour la dernière étape ?",
        "Le savais-tu ? Les codes s'activent généralement dans le menu du jeu, une fois par compte. Ça vaut toujours le coup d'en chercher de nouveaux 🎁",
    ),
    "pt": (
        "Amei essa atualização! O mapa novo está insano 🔥 Alguém já achou a área secreta?",
        "Dica pra quem é novo: guarde as primeiras recompensas para melhorias, compensa muito mais depois 👍",
        "Esse jogo é muito subestimado. A comunidade é incrível!",
        "Parabéns aos devs! Dá pra ver que deu muito trabalho ❤️",
        "Funciona no celular também? Perguntando por um amigo que joga no tablet 😄",
        "Dica: olha o menu de configurações do jogo. Tem um botão no topo pra resgatar códigos.",
        "Que trailer bonito 🎬 Qual novidade você mais quer ver?",
        "Jogo desde o começo e essa é minha atualização favorita até agora!",
        "Mais alguém farmando esse evento? Qual a melhor estratégia pra fase final?",
        "Curiosidade: normalmente dá pra resgatar códigos no menu do jogo, uma vez por conta. Sempre vale procurar novos 🎁",
    ),
    "ja": (
        "このアップデート最高！新マップがすごすぎる🔥 隠しエリアを見つけた人いる？",
        "初心者向けのコツ：最初の報酬は強化用に取っておくと、後でずっとお得だよ👍",
        "このゲーム、もっと評価されていいと思う。コミュニティも最高！",
        "開発者さん、おめでとう！すごく手間がかかっているのが伝わる❤️",
        "これってスマホでも動く？タブレットで遊んでる友達の代わりに質問😄",
        "コツ：ゲーム内の設定メニューを見てみて。上のほうにコード入力ボタンがあるよ。",
        "トレーラーかっこいい🎬 どの新要素が一番楽しみ？",
        "初期から遊んでるけど、今回のアプデが一番好き！",
        "このイベント周回してる人いる？最終ステージのおすすめ攻略は？",
        "豆知識：コードはたいていゲーム内メニューで1アカウントにつき1回使えるよ。新しいのは要チェック🎁",
    ),
}

# Stichwort -> passende Vorlagen (Nummern 1-10). Reihenfolge = Priorität.
_TOPICS = (
    ("trailer", (7,)),
    ("event", (9,)),
    ("map", (1,)),
    ("update", (4, 8, 1)),
    ("mobile", (5,)),
    ("code", (10, 6)),
)
_GENERIC = (3, 2, 4)

_KEYWORDS = {
    "en": {"trailer": r"\btrailers?\b", "event": r"\bevents?\b", "map": r"\bmaps?\b",
           "update": r"\bupdates?\b", "mobile": r"\b(mobile|phone|tablet|ipad)\b", "code": r"\bcodes?\b"},
    "de": {"trailer": r"\btrailer", "event": r"event", "map": r"\b(map|karte)\b",
           "update": r"(update|aktualisierung)", "mobile": r"\b(handy|mobile?|tablet|ipad)\b", "code": r"code"},
    "es": {"trailer": r"\b(tr[aá]iler|trailer)", "event": r"\beventos?\b", "map": r"\bmapas?\b",
           "update": r"(actualizaci[oó]n|\bupdate)", "mobile": r"\b(m[oó]vil|celular|tablet|ipad)\b",
           "code": r"\b(c[oó]digos?|codes?)\b"},
    "fr": {"trailer": r"(trailer|bande[- ]annonce)", "event": r"\b(events?|[ée]v[ée]nements?)\b",
           "map": r"\b(maps?|carte)\b", "update": r"(mise à jour|\bmaj\b|\bupdate)",
           "mobile": r"\b(mobile|portable|t[ée]l[ée]phone|tablette|ipad)\b", "code": r"\bcodes?\b"},
    "pt": {"trailer": r"\btrailer", "event": r"\beventos?\b", "map": r"\bmapas?\b",
           "update": r"(atualiza[çc][aã]o|\bupdate|\batt\b)", "mobile": r"\b(celular|mobile|tablet|ipad|telem[oó]vel)\b",
           "code": r"\b(c[oó]digos?|codes?)\b"},
    "ja": {"trailer": r"(トレーラー|予告|PV)", "event": r"イベント", "map": r"マップ",
           "update": r"(アップデート|アプデ|更新)", "mobile": r"(スマホ|モバイル|タブレット)", "code": r"コード"},
}


def _weighted_len(text: str) -> int:
    light = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
    return sum(1 if any(a <= ord(c) <= b for a, b in light) else 2 for c in text)


def _fits(text: str) -> bool:
    return len(text) <= MAX_REPLY_LEN and _weighted_len(text) <= X_WEIGHTED_LIMIT


def _find_game(text: str, games: list[dict]) -> dict | None:
    for game in sorted(games, key=lambda g: len(g.get("name") or ""), reverse=True):
        for name in (game.get("name"), (game.get("slug") or "").replace("-", " ")):
            # kein \b: in japanischem Text stehen Namen oft ohne Leerzeichen
            if name and re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text, re.IGNORECASE):
                return game
    return None


def suggest_reply_lang(tweet: dict, games: list[dict], index: int) -> tuple[str, str]:
    lang = detect_lang(tweet)
    text = _NOISE.sub(" ", tweet.get("text") or "")
    game = _find_game(tweet.get("text") or "", games)

    if game and code_ask_regex(lang).search(text):
        codes = [c["code"] for c in game.get("codes") or [] if c.get("code")]
        for count in (2, 1):
            if not codes:
                break
            joined = ("、" if lang == "ja" else ", ").join(codes[:count])
            reply = _DIRECT[lang].format(codes=joined, game=game["name"])
            if _fits(reply):
                return reply, f"Direkter Code ({game['name']}, {lang})"

    topic, numbers = "allgemein", _GENERIC
    for name, candidates in _TOPICS:
        if re.search(_KEYWORDS[lang][name], text, re.IGNORECASE):
            topic, numbers = name, candidates
            break
    number = numbers[index % len(numbers)]
    return _TEMPLATES[lang][number - 1], f"Vorlage {number} ({topic}, {lang})"


# --- Selbsttest -------------------------------------------------------------

_ASKS = {
    "en": ["Any new codes for Blox Fruits?", "Does anyone have Fisch codes", "I need a code for RIVALS pls",
           "Drop your Grow a Garden codes"],
    "de": ["Hat jemand Codes für Blox Fruits?", "Gibt es neue Fisch Codes?", "Ich brauche Codes für RIVALS",
           "Habt ihr noch Grow a Garden Codes"],
    "es": ["¿Alguien tiene códigos de Blox Fruits?", "Hay códigos nuevos para Fisch?",
           "Necesito códigos de RIVALS", "Pasen codes de Grow a Garden porfa"],
    "fr": ["Quelqu'un a des codes Blox Fruits ?", "Il y a des codes pour Fisch ?",
           "Je cherche des codes RIVALS", "Qui a des codes sur Grow a Garden"],
    "pt": ["Alguém tem códigos de Blox Fruits?", "Tem algum código novo do Fisch?",
           "Preciso de códigos do RIVALS", "Mandem código de Grow a Garden"],
    "ja": ["Blox Fruitsのコードある？", "Fischのコード教えてください", "誰かRIVALSのコードを知りませんか",
           "Grow a Gardenの新しいコード？"],
}
_CHAT = {
    "en": ["That new trailer is wild", "This event is so hard", "The new map is huge", "The update is out",
           "Is this game good on mobile", "I love how this code thing works", "Playing all night"],
    "de": ["Der neue Trailer ist da", "Das Event ist echt schwer", "Die neue Map ist riesig",
           "Das Update ist da", "Ich spiele das jetzt auf dem Handy", "Mein Code ging nicht",
           "Ich zocke die ganze Nacht"],
    "es": ["El tráiler nuevo está genial", "El evento está muy difícil", "El mapa nuevo es enorme",
           "Ya salió la actualización", "Lo juego en el celular", "El código no me funcionó",
           "Hoy juego toda la noche en el juego"],
    "fr": ["Le nouveau trailer est sorti", "Cet event est trop dur", "La nouvelle map est énorme",
           "La mise à jour est là", "Je joue sur mobile", "Le code ne marche pas", "Je vais jouer toute la nuit"],
    "pt": ["O trailer novo tá muito bom", "Esse evento tá muito difícil", "O mapa novo é enorme",
           "Saiu a atualização do jogo", "Eu jogo no celular", "O código não funcionou pra mim",
           "Vou jogar esse jogo a noite toda"],
    "ja": ["新しいトレーラーが出た", "このイベント難しい", "新マップが広すぎる", "アプデきた",
           "スマホで遊んでる", "コードが使えなかった", "今日は一晩中遊ぶ"],
}


def _selftest() -> None:
    games = [{"name": n, "slug": n.lower().replace(" ", "-"),
              "codes": [{"code": "WELCOME2026", "reward": "x"}, {"code": "BOOST_X2", "reward": "y"}]}
             for n in ("Blox Fruits", "RIVALS", "Fisch", "Grow a Garden")]
    link = re.compile(r"https?://|www\.|\b[\w-]+\.(com|online|net|gg|io|ly)\b", re.IGNORECASE)

    def check(reply: str, lang: str) -> None:
        assert reply and _fits(reply), (lang, reply)
        assert not link.search(reply), (lang, reply)
        assert not re.search(r"\{\w*\}", reply), (lang, reply)
        assert bool(_KANA.search(reply)) == (lang == "ja"), (lang, reply)
        if lang == "fr":
            assert not re.search(r"\S[!?:]", reply), (lang, reply)

    total = 0
    for lang in LANGS:
        assert len(_TEMPLATES[lang]) == 10
        for is_ask, texts in ((True, _ASKS[lang]), (False, _CHAT[lang])):
            for i, text in enumerate(texts):
                assert detect_lang({"text": text}) == lang, ("Erkennung", lang, text)
                assert bool(code_ask_regex(lang).search(text)) == is_ask, ("Regex", lang, text)
                reply, label = suggest_reply_lang({"text": text, "lang": lang}, games, i)
                check(reply, lang)
                assert label.startswith("Direkter Code") == is_ask, (label, text)
                assert label.endswith(f"{lang})"), label
                if not is_ask:
                    assert reply in _TEMPLATES[lang], (lang, reply)
                total += 1
        for template in _TEMPLATES[lang]:
            check(template, lang)
        for game in games:
            check(_DIRECT[lang].format(codes="WELCOME2026", game=game["name"]), lang)
    assert total >= 60

    for names in ([], [g["name"] for g in games], [f"Sehr Langes Testspiel Nummer {i}" for i in range(200)]):
        queries = build_queries(names)
        assert len(queries) <= MAX_QUERIES
        assert all(len(q) <= MAX_QUERY_LEN for q in queries)
        if names:
            assert queries[0].endswith("lang:en")
            assert {q.rsplit("lang:", 1)[1] for q in queries} == set(LANGS)

    print(f"OK: {total} Beispiel-Tweets, {len(LANGS)} Sprachen")


if __name__ == "__main__":
    _selftest()
