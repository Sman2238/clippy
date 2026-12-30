"""Text to speech behind one function. Providers: local (Kokoro, free, offline), elevenlabs, openai."""
from __future__ import annotations

import hashlib
import logging
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import httpx
import numpy as np

from config.resources import detect
from config.settings import get_settings
from tools.ffmpeg import Cancelled, MediaError, run
from tools.narration import read_wav, write_wav

log = logging.getLogger(__name__)
SR = 48000
LOCAL_DIR = "kokoro-int8-en-v0_19"
LEXICON = "lexicon-en-us.txt"
GENRE_VOICES = {"scary": "george", "mystery": "michael", "facts": "sarah", "funny": "bella"}  # local voices; others use the default
# Who speaks when a character talks: (local voice, pitch), the first one that is not the narrator's.
CHARACTERS = {"man": (("michael", 1.0), ("adam", 0.96)), "woman": (("sarah", 1.0), ("emma", 1.04)), "old_man": (("lewis", 0.94), ("george", 0.9)), "old_woman": (("isabella", 0.93), ("emma", 0.9)),
              "boy": (("sky", 1.36), ("nicole", 1.3)), "girl": (("bella", 1.24), ("sarah", 1.26)), "villain": (("george", 0.82), ("lewis", 0.8))}
LOCAL_VOICES = {"bella": 1, "nicole": 2, "sarah": 3, "sky": 4, "adam": 5, "michael": 6, "emma": 7, "isabella": 8, "george": 9, "lewis": 10}
OPENAI_VOICES = ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse")
CHUNK = 3000  # characters per hosted request
Progress = Callable[[float], None] | None
Check = Callable[[], bool] | None


class VoiceError(MediaError):
    """Shown to the user as is; retrying without a change gives the same answer."""


def split_text(text: str, limit: int) -> list[str]:
    """Whole sentences, packed up to `limit` characters."""
    out: list[str] = []
    for s in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()):
        s = s.strip()
        while len(s) > limit:
            cut = max(s.rfind(" ", 0, limit), 1)
            out.append(s[:cut])
            s = s[cut:].strip()
        if not s:
            continue
        if out and len(out[-1]) + len(s) + 1 <= limit:
            out[-1] += " " + s
        else:
            out.append(s)
    return out


def resolve(provider: str | None, voice: str | None) -> tuple[str, str]:
    """-> (provider, voice), or a VoiceError that says what is missing."""
    s = get_settings()
    provider = provider or s.tts_provider
    voice = voice or (s.tts_voice if provider == s.tts_provider else None)
    if provider == "local":
        voice = (voice or "adam").lower()
        if voice not in LOCAL_VOICES:
            raise VoiceError(f"There is no local voice {voice!r}. Available: {', '.join(LOCAL_VOICES)}.")
        if not (s.models_dir / LOCAL_DIR / "model.int8.onnx").exists() or not (s.models_dir / LEXICON).exists():
            raise VoiceError("The local voice model is not installed. Run deploy/fetch_models.py on the server.")
    elif provider == "elevenlabs":
        if not s.elevenlabs_api_key:
            raise VoiceError("ElevenLabs needs ELEVENLABS_API_KEY in the server's .env file.")
        if not voice:
            raise VoiceError("ElevenLabs needs a voice id: set story.voice or TTS_VOICE.")
        if not re.fullmatch(r"[A-Za-z0-9]{8,40}", voice):  # it becomes part of the URL
            raise VoiceError(f"{voice!r} is not an ElevenLabs voice id.")
    elif provider == "openai":
        if not s.openai_api_key:
            raise VoiceError("OpenAI speech needs OPENAI_API_KEY in the server's .env file.")
        voice = voice or "onyx"
    else:
        raise VoiceError(f"Unknown voice provider {provider!r}.")
    return provider, voice


def character(provider: str, narrator: str, speaker: str) -> tuple[str, float]:
    """-> (voice, pitch) of a speaking part. Hosted voices are chosen by the user, so there the narrator speaks all parts."""
    if provider != "local" or speaker not in CHARACTERS:
        return narrator, 1.0
    return next(x for x in CHARACTERS[speaker] if x[0] != narrator)


def cache_key(text: str, provider: str, voice: str, speed: float, delivery: str = "neutral", energy: str = "normal", take: int = 0, pitch: float = 1.0) -> str:
    """The same words in the same voice are never generated (or paid for) twice."""
    model = model_name(provider)
    parts = [text, provider, model, voice, f"{speed:g}"]
    if (delivery, energy, take) != ("neutral", "normal", 0):
        parts += [delivery, energy, str(take)]
    if pitch != 1:
        parts.append(f"pitch {pitch:g}")
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


# How a direction is turned into sound. Local: (tempo, loudness). ElevenLabs: (stability, style). OpenAI: an instruction in words.
DIRECTIONS = {
    "neutral": ((1.0, 1.0), (0.5, 0.2), "Tell it like a natural storyteller."),
    "excited": ((1.07, 1.12), (0.3, 0.55), "Excited, bright, leaning into the key words."),
    "tense": ((0.95, 0.95), (0.4, 0.45), "Tense and hushed, as if something is about to happen."),
    "whisper": ((0.92, 0.72), (0.35, 0.5), "Almost whispering, intimate and uneasy."),
    "funny": ((1.03, 1.04), (0.35, 0.5), "Playful, dry comic timing."),
    "sad": ((0.92, 0.9), (0.5, 0.4), "Quiet and sad."),
}
ENERGY = {"calm": (0.95, 0.12, "Keep it calm."), "normal": (1.0, 0.0, ""), "energetic": (1.05, -0.12, "High energy throughout.")}


def direct(provider: str, delivery: str, energy: str, take: int) -> tuple[float, float, dict]:
    """-> (tempo factor, loudness factor, extra request fields)"""
    (tempo, gain), (stability, style), words = DIRECTIONS[delivery]
    faster, steadier, more = ENERGY[energy]
    if provider == "local":
        return tempo * faster * (1 + 0.04 * ((-1) ** take) * ((take + 1) // 2) if take else 1), gain, {}  # the local model has no other way to say it differently
    if provider == "elevenlabs":
        extra = {"voice_settings": {"stability": round(min(1, max(0.15, stability + steadier)), 2), "similarity_boost": 0.75, "style": style, "use_speaker_boost": True}}
        return faster, 1.0, extra | ({"seed": 1000 + take} if take else {})
    return faster, 1.0, {"instructions": " ".join(x for x in (words, more, "Give a different reading than before." if take else "") if x)}


def synthesize(text: str, out: Path, provider: str, voice: str, speed: float, progress: Progress = None, cancelled: Check = None, *,
               delivery: str = "neutral", energy: str = "normal", take: int = 0, before: str = "", after: str = "", pitch: float = 1.0) -> None:
    """Write a 48 kHz mono WAV. `before` and `after` are the neighbouring sentences, for providers that use them to keep the intonation connected."""
    tempo, gain, extra = direct(provider, delivery, energy, take) if (delivery, energy, take) != ("neutral", "normal", 0) else (1.0, 1.0, {})
    speed = min(1.7, max(0.6, speed * tempo / pitch))  # changing the pitch also changes the length
    if provider == "elevenlabs":
        extra |= ({"previous_text": before[-300:]} if before else {}) | ({"next_text": after[:300]} if after else {})
    if not re.search(r"\w", text):
        raise VoiceError("The script has no words to speak.")
    part = out.with_suffix(".part.wav")
    if provider == "local":
        _local(text, part, voice, speed, progress, cancelled)
    else:
        _hosted(text, part, provider, voice, speed, progress, cancelled, extra)
    if gain != 1 or pitch != 1:
        x, rate = read_wav(part)
        if pitch != 1:
            x = np.interp(np.arange(0, len(x) - 1, pitch), np.arange(len(x)), x).astype(np.float32)
        write_wav(part, x * gain, rate)
    part.rename(out)


# ---------------------------------------------------------------- hosted

def _request(provider: str, text: str, voice: str, extra: dict) -> bytes:
    s = get_settings()
    if provider == "elevenlabs":
        url = f"{s.elevenlabs_base_url}/v1/text-to-speech/{voice}"
        kw = dict(params={"output_format": "mp3_44100_128"}, headers={"xi-api-key": s.elevenlabs_api_key.get_secret_value()},
                  json={"text": text, "model_id": s.elevenlabs_model} | extra)
    else:
        url = f"{s.openai_base_url}/v1/audio/speech"
        kw = dict(headers={"Authorization": f"Bearer {s.openai_api_key.get_secret_value()}"},
                  json={"model": s.openai_tts_model, "voice": voice, "input": text, "response_format": "mp3"} | extra)
    try:
        r = httpx.post(url, timeout=180, **kw)
    except httpx.HTTPError as e:
        raise RuntimeError(f"{provider} could not be reached: {type(e).__name__}") from e  # temporary: the job retries
    if r.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"{provider} answered {r.status_code}")
    if r.status_code != 200:
        why = {401: "the API key was rejected", 402: "the account has no credit left", 403: "the key may not use this voice or model",
               404: "the voice does not exist"}.get(r.status_code, r.text[:200])
        raise VoiceError(f"{provider} refused the narration: {why}.")
    return r.content


def _hosted(text: str, out: Path, provider: str, voice: str, speed: float, progress: Progress, cancelled: Check, extra: dict | None = None) -> None:
    parts = split_text(text, CHUNK)
    with tempfile.TemporaryDirectory(dir=out.parent) as d:
        audio = []
        for i, p in enumerate(parts):
            if cancelled and cancelled():
                raise Cancelled("cancelled")
            raw, wav = Path(d) / "p.mp3", Path(d) / "p.wav"
            raw.write_bytes(_request(provider, p, voice, extra or {}))
            run(["-v", "error", "-i", str(raw), "-af", f"atempo={speed:g}", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(wav)])
            audio.append(read_wav(wav)[0])
            if progress:
                progress((i + 1) / len(parts))
    write_wav(out, np.concatenate(audio), SR)


# ---------------------------------------------------------------- local

@lru_cache(maxsize=1)
def _known_words() -> frozenset[str]:
    with (get_settings().models_dir / LEXICON).open(encoding="utf-8") as f:
        return frozenset(line.split(" || ", 1)[0].lower() for line in f if " || " in line)


@lru_cache(maxsize=1)
def _symbols() -> frozenset[str]:
    lines = (get_settings().models_dir / LOCAL_DIR / "tokens.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(x.rsplit(" ", 1)[0] for x in lines if x.strip())


def _pronounce(token: str) -> str | None:
    """Phonemes for names, slang and numbers the dictionary lacks."""
    if not shutil.which("espeak-ng"):
        return None
    r = subprocess.run(["espeak-ng", "-q", "--ipa", "-v", "en-us", "--stdin"], input=token + "\n", capture_output=True, text=True, timeout=20)
    phones = [c for c in " ".join(r.stdout.split()) if c != " " and c in _symbols()]
    return " ".join(phones) or None


def _placeholder(n: int) -> str:
    return "qzx" + "".join(chr(97 + int(d)) for d in f"{n:04d}") + "xzq"


def prepare_local(text: str) -> tuple[str, dict[str, str]]:
    """The engine silently skips unknown words, so each one is replaced by a made-up key with its own dictionary entry."""
    text = text.replace("’", "'").replace("‘", "'")
    text = re.sub(r"\$(\d[\d,.]*\d|\d)(\s*(?:thousand|million|billion|k|m)\b)?", lambda m: f"{m[1]}{m[2] or ''} dollars", text, flags=re.I)
    known, extra, keys = _known_words(), {}, {}

    def one(m: re.Match) -> str:
        w = m[0]
        if w.lower() in known or all(p.lower() in known for p in w.split("-")):
            return w
        if w not in keys:
            phones = _pronounce(w)
            if phones is None:
                log.warning("no pronunciation for %r", w)
                return " ".join(re.sub(r"[^A-Za-z]", "", w)) or " "  # spell it rather than drop it
            keys[w] = _placeholder(len(keys))
            extra[keys[w]] = phones
        return keys[w]

    return re.sub(r"[^\W_](?:[\w'%&+:.,\-]*[\w%+])?", one, text), extra


_loaded: list = []


def _engine(so, cfg):
    if not _loaded:
        _loaded.append(so.OfflineTts(cfg))
    return _loaded[0]


def _local(text: str, out: Path, voice: str, speed: float, progress: Progress, cancelled: Check) -> None:
    import sherpa_onnx as so

    m = get_settings().models_dir
    ready, extra = prepare_local(text)
    with tempfile.TemporaryDirectory(dir=out.parent) as d:
        files = [str(m / LEXICON)]
        if extra:
            own = Path(d) / "extra.txt"
            own.write_text("".join(f"{k} || {v}\n" for k, v in extra.items()), encoding="utf-8")
            files.append(str(own))
        k = m / LOCAL_DIR
        cfg = so.OfflineTtsConfig(max_num_sentences=1, model=so.OfflineTtsModelConfig(num_threads=detect().threads_per_job, kokoro=so.OfflineTtsKokoroModelConfig(
            model=str(k / "model.int8.onnx"), voices=str(k / "voices.bin"), tokens=str(k / "tokens.txt"), lexicon=",".join(files))))
        tts = _engine(so, cfg) if not extra else so.OfflineTts(cfg)
        audio, parts = [], split_text(ready, 220)
        for i, p in enumerate(parts):
            if cancelled and cancelled():
                raise Cancelled("cancelled")
            a = tts.generate(p, sid=LOCAL_VOICES[voice], speed=speed)
            if len(a.samples):
                audio += [np.asarray(a.samples, np.float32), np.zeros(int(a.sample_rate * 0.12), np.float32)]
                rate = a.sample_rate
            if progress:
                progress((i + 1) / len(parts))
        if not audio:
            raise VoiceError("The local voice could not read this script. It only speaks English.")
        raw = Path(d) / "raw.wav"
        write_wav(raw, np.concatenate(audio), rate)
        run(["-v", "error", "-i", str(raw), "-ar", str(SR), "-c:a", "pcm_s16le", str(out)])


def model_name(provider: str) -> str:
    s = get_settings()
    return {"local": LOCAL_DIR, "elevenlabs": s.elevenlabs_model, "openai": s.openai_tts_model}[provider]
