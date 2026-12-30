"""Narration audio: validation, tightening pauses, word timing that is exact to a few hundredths of a second."""
from __future__ import annotations

import difflib
import json
import re
import subprocess
import wave
from pathlib import Path

import numpy as np

from tools.ffmpeg import ALLOWED_FORMATS, MediaError, run
from tools.specs import Word

AUDIO_EXT = {".ogg", ".oga", ".opus", ".mp3", ".wav", ".m4a", ".aac", ".flac", ".webm"}
AUDIO_FORMATS = ALLOWED_FORMATS | {"ogg", "mp3", "wav", "flac", "aac"}
RATE = 48000
STEP = 0.01


# ---------------------------------------------------------------- files

def probe_audio(path: Path) -> float:
    """Duration in seconds of the first audio track."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_format", "-show_streams", "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise MediaError("The audio could not be read within 60 seconds.") from None
    if r.returncode:
        raise MediaError("This is not a readable audio file.")
    data = json.loads(r.stdout)
    fmt = data.get("format", {})
    if not set(fmt.get("format_name", "").split(",")) & AUDIO_FORMATS:
        raise MediaError(f"Unsupported audio format: {fmt.get('format_name', 'unknown')}")
    if not any(s["codec_type"] == "audio" for s in data.get("streams", [])):
        raise MediaError("The file has no sound.")
    d = float(fmt.get("duration") or 0)
    if d <= 0:
        raise MediaError("The audio has no usable length.")
    return d


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768, w.getframerate()


def write_wav(path: Path, x: np.ndarray, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


# ---------------------------------------------------------------- silence

def quiet(x: np.ndarray, rate: int, step: float = STEP) -> np.ndarray:
    """True for every 10 ms step without speech. Empty of silences when music or noise runs under the voice."""
    hop = int(rate * step)
    n = len(x) // hop
    if not n:
        return np.zeros(0, bool)
    rms = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(1))
    loud, floor = np.percentile(rms, 95), np.percentile(rms, 5)
    return rms < max(0.0015, min(loud * 0.06, max(floor * 3, loud * 0.025)))


def silences(x: np.ndarray, rate: int, least: float) -> list[tuple[float, float]]:
    q = np.concatenate([[False], quiet(x, rate), [False]]).astype(np.int8)
    edges = np.flatnonzero(np.diff(q))
    return [(a * STEP, b * STEP) for a, b in zip(edges[::2], edges[1::2]) if (b - a) * STEP >= least]


def tighten(src: Path, dst: Path, max_pause: float, **kw) -> float:
    """A copy with long pauses shortened and the dead air at both ends removed. -> duration"""
    tmp = dst.with_suffix(".in.wav")
    run(["-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(tmp)], **kw)
    x, _ = read_wav(tmp)
    tmp.unlink()
    total = len(x) / RATE
    keep, pos = [], 0.0
    for a, b in silences(x, RATE, 0.08):
        first, last = a <= 0.02, b >= total - 0.03
        room = 0.06 if first else 0.3 if last else max_pause
        if b - a <= room:
            continue
        cut0, cut1 = (a, b - room) if first else (a + room, b) if last else (a + room / 2, b - room / 2)
        keep.append((pos, cut0))
        pos = cut1
    keep.append((pos, total))
    parts, ramp = [], int(0.004 * RATE)
    for a, b in keep:
        p = x[int(a * RATE): int(b * RATE)].copy()
        if len(p) > 2 * ramp:
            p[:ramp] *= np.linspace(0, 1, ramp)
            p[-ramp:] *= np.linspace(1, 0, ramp)
        parts.append(p)
    y = np.concatenate(parts)
    if len(y) < RATE:
        raise MediaError("I can't hear any narration in that recording.")
    part = dst.with_suffix(".part.wav")
    write_wav(part, y, RATE)
    part.rename(dst)
    return len(y) / RATE


# ---------------------------------------------------------------- word timing

def snap_words(words: list[Word], x: np.ndarray, rate: int) -> None:
    """Whisper is vague about where a word begins after a pause. The waveform is not."""
    gaps = silences(x, rate, 0.07)
    for i, w in enumerate(words):
        prev = words[i - 1] if i else None
        near = [(a, b) for a, b in gaps if abs(b - w.start) < 0.3 and b < w.end - 0.02 and (prev is None or b > prev.start + 0.05)]
        if near:
            a, b = min(near, key=lambda g: abs(g[1] - w.start))
            w.start = round(b, 3)
            if prev and prev.end > a > prev.start:
                prev.end = round(a, 3)
    for a, b in zip(words, words[1:]):
        b.start = max(b.start, round(a.start + 0.03, 3))
        a.end = min(max(a.end, a.start + 0.03), b.start)
    if words:
        words[-1].end = max(words[-1].end, words[-1].start + 0.03)


def _key(t: str) -> str:
    return re.sub(r"[^\w]", "", t.lower())


def align_script(script: str, heard: list[Word]) -> tuple[list[Word], float]:
    """The author's spelling with the recording's timing. -> (words, how well the two agree 0..1)"""
    want = [t for t in script.split() if _key(t)]
    m = difflib.SequenceMatcher(None, [_key(t) for t in want], [_key(w.text) for w in heard], autojunk=False)
    out: list[Word] = []

    def spread(texts: list[str], t0: float, t1: float) -> None:
        sizes = np.cumsum([0] + [len(t) + 1 for t in texts]) / sum(len(t) + 1 for t in texts)
        out.extend(Word(text=t, start=round(t0 + a * (t1 - t0), 3), end=round(t0 + b * (t1 - t0), 3), prob=0.5) for t, a, b in zip(texts, sizes, sizes[1:]))

    for op, a0, a1, b0, b1 in m.get_opcodes():
        if op == "equal":
            out.extend(heard[b].model_copy(update={"text": want[a]}) for a, b in zip(range(a0, a1), range(b0, b1)))
        elif op == "replace":
            spread(want[a0:a1], heard[b0].start, heard[b1 - 1].end)
        elif op == "delete" and heard:  # written but not heard: fit it between its neighbours
            t0 = out[-1].end if out else max(0.0, heard[0].start - 0.2)
            t1 = heard[b0].start if b0 < len(heard) else t0 + 0.12 * (a1 - a0)
            if t1 - t0 < 0.06 * (a1 - a0) and out:  # no room: share the time of the word before
                last = out.pop()
                spread([last.text, *want[a0:a1]], last.start, max(last.end, t1))
            else:
                spread(want[a0:a1], t0, t1)
    return out, m.ratio()


def time_words(x: np.ndarray, script: str | None, language: str | None = None, on_progress=None, cancelled=None) -> tuple[list[Word], str]:
    """The words of a 16 kHz recording with exact times, spelled as in the script when there is one that matches."""
    from tools import aligner, speech

    heard, lang = speech.transcribe(x, language, on_progress, cancelled)
    if not heard:
        raise MediaError("I can't hear any words in the narration.")
    words = heard
    if script:
        ours, agree = align_script(script, heard)
        if agree >= 0.6:  # otherwise the recording says something else: trust the ears
            words = ours
    if aligner.available(lang):
        aligner.align(words, x)
    snap_words(words, x, 16000)
    return words, lang
