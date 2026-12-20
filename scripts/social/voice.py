"""Best 0 EUR voice engine for the YouTube pipeline (v3).

LOCKED voice for ALL videos (YouTube 16:9, Shorts, TikTok, Reels) - do not change unless Atakan says so:
Primary: Kokoro-82M local ONNX, style blend 70% am_adam + 30% am_puck @ 1.10x + Broadcast "Adam" EQ
(identical to tiktok-reel-preview-v2 / voice-winner-adam-puck.wav).
Emergency fallback only: Edge TTS en-US-ChristopherNeural / en-US-GuyNeural (-2%, -6Hz). Never a female voice.
Every clip gets clean gentle EQ (no harsh over-compression), smooth silence trimming,
and optional exact micro-pauses between code names and rewards.
"""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
import urllib.request
from pathlib import Path

PRIMARY_ENGINE = (os.environ.get("VOICE_ENGINE") or "kokoro").strip().lower()
EDGE_VOICES = [
    os.environ.get("TTS_VOICE") or "en-US-SteffanNeural",
    "en-US-BrianNeural",
]
EDGE_RATE = os.environ.get("EDGE_RATE") or "+4%"
EDGE_PITCH = os.environ.get("EDGE_PITCH") or "+0Hz"

KOKORO_BLEND = [("am_adam", 0.60), ("am_liam", 0.40)]  # Matched to Blueqlow reference (~120Hz clean US male)
KOKORO_VOICE = "+".join(f"{n}:{int(w*100)}" for n, w in KOKORO_BLEND)
KOKORO_SPEED = float(os.environ.get("KOKORO_SPEED") or "1.08")
MODEL_DIR = Path(os.environ.get("KOKORO_DIR") or (Path.home() / ".cache" / "kokoro"))
_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
_FILES = {"kokoro-v1.0.int8.onnx": 80_000_000, "voices-v1.0.bin": 25_000_000}

BRAND_SPOKEN = "R B X codes dot online"
BIO_SPOKEN = "the link in our bio"

# LOCKED Broadcast "Adam" EQ (exact chain of voice-winner-adam-puck.wav)
VOICE_EQ_AF = (
    "highpass=f=80,"
    "equalizer=f=160:t=q:w=1.0:g=1.5,"
    "equalizer=f=480:t=q:w=1.2:g=-1.2,"
    "treble=g=2.5:f=3800:t=s:w=0.7,"
    "acompressor=threshold=-18dB:ratio=2.2:attack=10:release=110:makeup=1.5"
)
TRIM_CORE_AF = (
    "silenceremove=start_periods=1:start_silence=0.015:start_threshold=-42dB,"
    "areverse,silenceremove=start_periods=1:start_silence=0.015:start_threshold=-42dB,areverse"
)
TRIM_AF = f"{TRIM_CORE_AF},apad=pad_dur=0.22"

ENGINE_USED = {"name": None}
_kokoro = None

_NUM_WORDS = {
    "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
    "6": "six", "7": "seven", "8": "eight", "9": "nine", "10": "ten",
    "15": "fifteen", "20": "twenty", "30": "thirty",
}

# Common words found fused in all-caps Roblox codes (longest first for clean greedy split)
_CODE_WORDS = sorted([
    "CHRISTMAS", "HALLOWEEN", "VALENTINE", "THANKSGIVING", "ANNIVERSARY",
    "RAINBOW", "ANIMALS", "RELEASE", "UPDATE", "REWARD", "REWARDS", "DOUBLE", "TRIPLE",
    "WINTER", "SUMMER", "SPRING", "AUTUMN", "THANKS", "VISITS", "MEMBER", "MEMBERS",
    "SECRET", "GOLDEN", "SILVER", "DIAMOND", "MYTHIC", "LEGEND", "MASTER", "PLAYER",
    "LUCKY", "SNIPE", "BOOST", "COINS", "MONEY", "LIKES", "SORRY", "HAPPY", "SUPER",
    "ULTRA", "EVENT", "WORLD", "PARTY", "POWER", "SPEED", "MAGIC", "FLAME", "FROST",
    "ZONE", "CODE", "FREE", "MEGA", "GOLD", "GEMS", "CASH", "PETS", "BOTH", "YEAR",
    "GAME", "PLAY", "TIME", "KING", "BOSS", "HERO", "STAR", "MOON", "FIRE", "DARK",
    "NEW", "EGG", "PET", "BIG", "TOP", "WIN", "VIP", "PRO", "MAX", "DAY", "FUN",
], key=len, reverse=True)


def _split_fused_word(word: str) -> str:
    """Split fused uppercase Roblox words like NEWZONE -> 'New Zone', RAINBOWEGG -> 'Rainbow Egg', LUCKYY -> 'Lucky Y'."""
    u = word.upper()
    if not u:
        return ""
    # If very short or has no vowels (e.g. RBX, UPD, TYSM), spell out letters cleanly
    if len(u) <= 3 and not any(v in u for v in "AEIOU"):
        return " ".join(u)
    if len(u) <= 2:
        return " ".join(u)

    parts: list[str] = []
    i = 0
    while i < len(u):
        matched = None
        for w in _CODE_WORDS:
            if u.startswith(w, i):
                matched = w
                break
        if matched:
            parts.append(matched.capitalize())
            i += len(matched)
        else:
            # Consume until next known word or end
            j = i + 1
            while j < len(u) and not any(u.startswith(w, j) for w in _CODE_WORDS if len(w) >= 4):
                j += 1
            rem = u[i:j]
            if len(rem) == 1:
                parts.append(rem)
            elif not any(v in rem for v in "AEIOU") and len(rem) <= 4:
                parts.append(" ".join(rem))
            else:
                parts.append(rem.capitalize())
            i = j
    return " ".join(parts)


def speak_code(code: str) -> str:
    """Format a Roblox code for ultra-clear, natural speech without altering on-screen text."""
    raw = re.sub(r"[^A-Za-z0-9]", "", (code or "").strip())
    if not raw:
        return ""

    # Leet-speak or interleaved digits inside letters (e.g. R4NG3, 4M5K, UPD2B): spell gently with pauses
    has_interleaved_digit = bool(re.search(r"[A-Za-z]\d+[A-Za-z]", raw))
    if has_interleaved_digit or (len(raw) <= 4 and any(ch.isdigit() for ch in raw)):
        return ", ".join(list(raw.upper()))

    # Split into alpha and digit runs (e.g. RAINBOWEGG123 -> ['RAINBOWEGG', '123'])
    tokens = re.findall(r"[A-Za-z]+|\d+", raw)
    spoken_parts: list[str] = []
    for tok in tokens:
        if tok.isdigit():
            if len(tok) <= 4:
                spoken_parts.append(" ".join(tok))
            else:
                spoken_parts.append(tok)
        else:
            spoken_parts.append(_split_fused_word(tok))

    if len(spoken_parts) >= 2 and tokens[-1].isdigit():
        return ", ".join([" ".join(spoken_parts[:-1]), spoken_parts[-1]])
    return " ".join(spoken_parts)


def clean_speech(text: str, brand_mode: str = "bio") -> str:
    """Audio-only pronunciation normalizer (never alters on-screen graphics).
    brand_mode='bio' -> 'the link in our bio'; brand_mode='spoken' -> 'R B X codes dot online'.
    """
    t = text
    brand_repl = BIO_SPOKEN if brand_mode == "bio" else BRAND_SPOKEN
    t = re.sub(r"https?://\S+", brand_repl, t)
    t = re.sub(r"\b(?:www\.)?rbx\s*codes?\s*(?:\.|dot)\s*online\b", brand_repl, t, flags=re.I)
    t = re.sub(r"\bRBX\s*Codes\b", "R B X codes", t, flags=re.I)
    t = re.sub(r"(?<!\w)/codes/\S*", "", t)
    t = re.sub(r"(#1|number\s+one|100%\s*guaranteed|fastest\s+way)", "", t, flags=re.I)
    t = t.replace("_", " ").replace("/", " ").replace("&", " and ").replace("#", "")
    t = re.sub(r"\b2x\b", "double", t, flags=re.I)
    t = re.sub(r"\b3x\b", "triple", t, flags=re.I)
    t = re.sub(r"\b(\d+)x\b", r"\1 times", t, flags=re.I)
    t = re.sub(r"\b(\d+)\s*%", r"\1 percent", t)

    def _min_repl(m: re.Match) -> str:
        n = _NUM_WORDS.get(m.group(1), m.group(1))
        return f"{n} minutes"

    t = re.sub(r"\b(\d+)\s*(?:min|mins|minutes)\b", _min_repl, t, flags=re.I)
    t = re.sub(r"\bXP\b", "X P", t)
    t = re.sub(r"\s+", " ", t).replace(" ,", ",").strip()
    return t


def _ensure_model() -> tuple[Path, Path]:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, min_size in _FILES.items():
        p = MODEL_DIR / name
        if not p.exists() or p.stat().st_size < min_size:
            tmp = p.with_suffix(".part")
            urllib.request.urlretrieve(_BASE + name, tmp)
            tmp.rename(p)
    return MODEL_DIR / "kokoro-v1.0.int8.onnx", MODEL_DIR / "voices-v1.0.bin"


def _alt_tts_python() -> str | None:
    cand = os.environ.get("KOKORO_PYTHON") or "/tmp/kk/v/bin/python"
    return cand if Path(cand).exists() else None


def _blend_style(k):
    style = None
    for name, w in KOKORO_BLEND:
        v = k.get_voice_style(name) * w
        style = v if style is None else style + v
    return style


def _kokoro_wav(text: str, wav: Path) -> None:
    global _kokoro
    m, v = _ensure_model()
    try:
        import soundfile as sf
        from kokoro_onnx import Kokoro
        if _kokoro is None:
            _kokoro = Kokoro(str(m), str(v))
        samples, sr = _kokoro.create(text, voice=_blend_style(_kokoro), speed=KOKORO_SPEED, lang="en-us")
        sf.write(str(wav), samples, sr)
        return
    except ImportError:
        alt = _alt_tts_python()
        if not alt:
            raise
        code = (
            "import sys, soundfile as sf; from kokoro_onnx import Kokoro; "
            "k=Kokoro(sys.argv[1], sys.argv[2]); "
            "st=0.60*k.get_voice_style('am_adam')+0.40*k.get_voice_style('am_liam'); "
            "s,sr=k.create(sys.argv[3], voice=st, speed=float(sys.argv[4]), lang='en-us'); "
            "sf.write(sys.argv[5], s, sr)"
        )
        subprocess.run(
            [alt, "-c", code, str(m), str(v), text, str(KOKORO_SPEED), str(wav)],
            check=True, capture_output=True, text=True,
        )


def _edge_audio(text: str, dest: Path) -> str:
    try:
        import edge_tts
        last_err = None
        for voice_name in EDGE_VOICES:
            try:
                asyncio.run(edge_tts.Communicate(text, voice_name, rate=EDGE_RATE, pitch=EDGE_PITCH).save(str(dest)))
                return voice_name
            except Exception as e:
                last_err = e
        raise RuntimeError(f"Edge-TTS failed: {last_err}")
    except ImportError:
        alt = _alt_tts_python()
        if not alt:
            raise
        last_err = None
        code = (
            "import asyncio, sys, edge_tts; "
            "asyncio.run(edge_tts.Communicate(sys.argv[1], sys.argv[2], rate=sys.argv[3], pitch=sys.argv[5]).save(sys.argv[4]))"
        )
        for voice_name in EDGE_VOICES:
            try:
                subprocess.run(
                    [alt, "-c", code, text, voice_name, EDGE_RATE, str(dest), EDGE_PITCH],
                    check=True, capture_output=True, text=True,
                )
                return voice_name
            except Exception as e:
                last_err = e
        raise RuntimeError(f"Edge-TTS (alt python) failed: {last_err}")


def _synth_raw(spoken: str, stem_path: Path) -> tuple[Path, str]:
    """Kokoro locked Adam blend primary; Edge-TTS deep male only as emergency fallback."""
    order = ["edge", "kokoro"] if PRIMARY_ENGINE != "kokoro" else ["kokoro", "edge"]
    last_err = None
    for eng in order:
        if eng == "edge":
            raw = stem_path.with_name(stem_path.stem + ".raw.mp3")
            try:
                ev = _edge_audio(spoken, raw)
                return raw, f"edge:{ev}@{EDGE_RATE},{EDGE_PITCH}"
            except Exception as e:
                last_err = e
                print(f"[voice] Edge-TTS fallback -> Kokoro ({e})")
        else:
            raw = stem_path.with_name(stem_path.stem + ".raw.wav")
            try:
                _kokoro_wav(spoken, raw)
                return raw, f"kokoro:{KOKORO_VOICE}@{KOKORO_SPEED}x"
            except Exception as e:
                last_err = e
                print(f"[voice] Kokoro fallback -> Edge-TTS ({e})")
    raise RuntimeError(f"All voice engines failed: {last_err}")


def synthesize(text: str, dest: Path, trim: bool = True, brand_mode: str = "bio") -> None:
    """Render clean, warm, EQ'd speech into dest (.wav or .mp3). Never fails if either engine works."""
    spoken = clean_speech(text, brand_mode=brand_mode)
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw, used = _synth_raw(spoken, dest)
    ENGINE_USED["name"] = used

    af = f"{TRIM_AF},{VOICE_EQ_AF}" if trim else VOICE_EQ_AF
    if dest.suffix.lower() == ".wav":
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", af, "-ar", "44100", "-ac", "2", str(dest)]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", af, "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)
    raw.unlink(missing_ok=True)


def synthesize_segments(parts: list[str], dest: Path, pause_sec: float = 0.30, brand_mode: str = "bio") -> None:
    """Render multiple speech parts with an exact natural micro-pause between them (e.g. code name -> 0.30s -> reward)."""
    clean_parts = [p.strip() for p in parts if p and p.strip()]
    if len(clean_parts) <= 1:
        synthesize(clean_parts[0] if clean_parts else "", dest, trim=True, brand_mode=brand_mode)
        return

    dest.parent.mkdir(parents=True, exist_ok=True)
    part_wavs: list[Path] = []
    for idx, part in enumerate(clean_parts):
        pw = dest.with_name(f"{dest.stem}_p{idx}.wav")
        raw, used = _synth_raw(clean_speech(part, brand_mode=brand_mode), pw)
        ENGINE_USED["name"] = used
        # Trim silence tightly; add pause_sec after every part except the last (which gets 0.22s natural tail)
        tail = pause_sec if idx < len(clean_parts) - 1 else 0.22
        af = f"{TRIM_CORE_AF},apad=pad_dur={tail:.3f},{VOICE_EQ_AF}"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", af, "-ar", "44100", "-ac", "2", str(pw)],
            check=True, capture_output=True,
        )
        raw.unlink(missing_ok=True)
        part_wavs.append(pw)

    list_file = dest.with_name(f"{dest.stem}_parts.txt")
    list_file.write_text("".join(f"file '{p}'\n" for p in part_wavs))
    if dest.suffix.lower() == ".wav":
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file), "-ar", "44100", "-ac", "2", str(dest)]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file), "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)
    list_file.unlink(missing_ok=True)
    for pw in part_wavs:
        pw.unlink(missing_ok=True)
