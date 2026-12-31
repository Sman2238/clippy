"""Sound for story videos: original music and effects made on this server, and the mix under the narration.

Files in assets/music and assets/sfx whose name starts with a mood or effect name are used first (bring your own licensed sound).
Otherwise everything is synthesised here from scratch, so there is nothing to license.
"""
from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from pathlib import Path

import numpy as np

from config.settings import get_settings
from tools import render
from tools.ffmpeg import run
from tools.files import list_assets, resolve_asset
from tools.narration import RATE, read_wav, write_wav
from tools.story_specs import MOODS, Cue

log = logging.getLogger(__name__)
VERSION = 1
MIN_LEAD_DB = 12.0        # the voice stays at least this far above the music while someone speaks
AUDIO = (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus")
Check = Callable[[], bool] | None


# ---------------------------------------------------------------- synthesis

def _t(sec: float) -> np.ndarray:
    return np.arange(int(sec * RATE)) / RATE


def _band(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    f = np.fft.rfft(x)
    hz = np.fft.rfftfreq(len(x), 1 / RATE)
    f *= 1 / (1 + (hz / hi) ** 6) * (1 - 1 / (1 + (hz / max(lo, 1)) ** 6))
    return np.fft.irfft(f, len(x))


def _norm(x: np.ndarray, peak: float = 0.8) -> np.ndarray:
    return (x / max(1e-9, np.abs(x).max()) * peak).astype(np.float32)


def effect(name: str) -> tuple[np.ndarray, float]:
    """-> (samples, seconds from the start to the moment that belongs on the cue)"""
    rng = np.random.default_rng(int(hashlib.sha256(name.encode()).hexdigest()[:8], 16))
    if name == "whoosh":
        t = _t(0.55)
        n = rng.standard_normal(len(t))
        x = sum(_band(n, f, f * 2.2) * np.exp(-((t - 0.1 - i * 0.07) / 0.07) ** 2) for i, f in enumerate((300, 600, 1100, 1900, 3000)))
        return _norm(x, 0.5), 0.22
    if name == "impact":
        t = _t(1.3)
        x = np.sin(2 * np.pi * (38 * t + 9 * (1 - np.exp(-t * 14)))) * np.exp(-t * 4) + 0.35 * _band(rng.standard_normal(len(t)), 60, 900) * np.exp(-t * 18)
        return _norm(np.tanh(1.6 * x), 0.9), 0.0
    if name == "riser":
        t = _t(1.6)
        k = t / t[-1]
        n = rng.standard_normal(len(t))
        x = 0.5 * _band(n, 500, 2500) * k**2 + 0.5 * _band(n, 2000, 7000) * k**4 + 0.25 * np.sin(2 * np.pi * (180 * t + 170 * t**2)) * k**2
        x[-int(0.03 * RATE):] *= np.linspace(1, 0, int(0.03 * RATE))
        return _norm(x, 0.5), 1.57
    if name == "pop":
        t = _t(0.12)
        return _norm(np.sin(2 * np.pi * (420 * t + 1900 * t**2)) * np.exp(-t * 45), 0.6), 0.0
    if name == "ding":
        t = _t(1.1)
        return _norm(sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t * d) for f, a, d in ((1318.5, 1, 4), (2637, 0.4, 6), (3951, 0.2, 9))) * np.minimum(1, t * 400), 0.5), 0.0
    if name == "sting":
        t = _t(1.7)
        x = sum(np.sign(np.sin(2 * np.pi * f * t + np.sin(2 * np.pi * 6 * t) * 0.4)) for f in (233.1, 246.9, 349.2, 370.0, 493.9))
        return _norm(_band(x, 120, 2600) * np.exp(-t * 2.4) * np.minimum(1, t * 120), 0.65), 0.0
    if name == "heartbeat":
        t = _t(1.5)
        beat = lambda at, a: a * np.sin(2 * np.pi * 52 * np.clip(t - at, 0, None)) * np.exp(-np.clip(t - at, 0, None) * 16) * (t >= at)  # noqa: E731
        return _norm(beat(0, 1) + beat(0.22, 0.7) + beat(0.85, 1) + beat(1.07, 0.7), 0.95), 0.0
    if name == "glitch":
        t = _t(0.4)
        hold = np.repeat(rng.uniform(-1, 1, len(t) // 260 + 1), 260)[: len(t)]
        gate = np.repeat(rng.random(len(t) // 1900 + 1) > 0.35, 1900)[: len(t)]
        return _norm(_band(hold * gate, 200, 6000) * np.exp(-t * 3), 0.45), 0.0
    raise ValueError(f"unknown effect {name!r}")


# mood: (beats per minute, root in Hz, chords as semitones above the root, drums, arpeggio, brightness in Hz)
RECIPES = {
    "tense": (92, 55.0, [(0, 7, 12, 15), (0, 7, 13, 15), (-4, 3, 8, 12), (-2, 5, 10, 13)], "pulse", False, 900),
    "scary": (60, 49.0, [(0, 6, 12, 13), (0, 7, 11, 15), (1, 6, 13, 18), (0, 6, 12, 13)], "none", False, 600),
    "mysterious": (76, 58.27, [(0, 7, 14, 15), (-4, 8, 12, 15), (-2, 5, 14, 17), (0, 7, 12, 19)], "none", True, 1300),
    "epic": (112, 55.0, [(0, 7, 12, 15), (-4, 3, 8, 12), (3, 10, 15, 19), (-2, 5, 10, 14)], "big", True, 1800),
    "funny": (118, 65.41, [(0, 7, 12, 16), (5, 9, 12, 17), (7, 11, 14, 19), (0, 4, 12, 16)], "light", True, 2600),
    "happy": (120, 65.41, [(0, 7, 12, 16), (-3, 4, 9, 12), (5, 9, 12, 17), (7, 11, 14, 19)], "light", True, 2600),
    "emotional": (66, 58.27, [(0, 7, 12, 16), (-3, 4, 9, 12), (-7, 5, 9, 12), (-5, 2, 7, 11)], "none", True, 1700),
    "calm": (72, 65.41, [(0, 7, 12, 16), (-3, 4, 12, 16), (5, 9, 12, 19), (0, 7, 14, 16)], "none", True, 1200),
}
assert set(RECIPES) == set(MOODS)


def compose(mood: str) -> np.ndarray:
    """An eight-bar loop."""
    bpm, root, chords, drums, arp, bright = RECIPES[mood]
    rng = np.random.default_rng(list(RECIPES).index(mood) + 11)
    beat = 60 / bpm
    bar = 4 * beat
    out = np.zeros(int(8 * bar * RATE) + RATE)

    def add(x: np.ndarray, at: float, gain: float) -> None:
        a = int(at * RATE)
        x = x[: len(out) - a]
        out[a: a + len(x)] += gain * x

    for i in range(8):
        chord = chords[i % 4]
        t = _t(bar + 0.6)
        env = np.minimum(1, t / 0.5) * np.minimum(1, (t[-1] - t) / 0.6)
        pad = sum(np.sin(2 * np.pi * root * 2 * 2 ** (s / 12) * d * t + p) * (1 + 0.3 * np.sin(2 * np.pi * (0.2 + 0.07 * j) * t)) + 0.35 * np.sin(4 * np.pi * root * 2 * 2 ** (s / 12) * d * t)
                  for j, s in enumerate(chord) for d, p in ((0.997, 0), (1.003, 1.7)))
        add(_band(pad, 60, bright) * env, i * bar, 0.055)
        tb = _t(bar)
        add(np.tanh(1.5 * np.sin(2 * np.pi * root * 2 ** (chord[0] / 12) * tb)) * np.exp(-tb * 0.7), i * bar, 0.16)
        for k in range(8):
            at = i * bar + k * beat / 2
            if arp and rng.random() < 0.82:
                f, tn = root * 4 * 2 ** (chord[(k * 3 + i) % 4] / 12) * (2 if k % 4 == 3 else 1), _t(0.7)
                add((np.sin(2 * np.pi * f * tn) + 0.3 * np.sin(6 * np.pi * f * tn) * np.exp(-tn * 14)) * np.exp(-tn * 6.5) * np.minimum(1, tn * 300), at, 0.07)
            if drums == "pulse":
                tk = _t(0.2)
                add(np.sin(2 * np.pi * root * 2 * tk) * np.exp(-tk * 18), at, 0.13)
            kick = (k in (0, 4)) if drums != "big" else k in (0, 3, 4, 6)
            if drums in ("light", "big") and kick:
                tk = _t(0.35)
                add(np.sin(2 * np.pi * (46 * tk + 5 * (1 - np.exp(-tk * 30)))) * np.exp(-tk * 11), at, 0.32 if drums == "big" else 0.2)
            if drums in ("light", "big") and k in (2, 6):
                tk = _t(0.2)
                add(_band(rng.standard_normal(len(tk)), 900, 6000) * np.exp(-tk * 24), at, 0.09)
            if drums == "light":
                tk = _t(0.05)
                add(_band(rng.standard_normal(len(tk)), 6000, 14000) * np.exp(-tk * 90), at, 0.05)
    loop = out[: int(8 * bar * RATE)]
    tail = out[len(loop):]
    loop[: len(tail)] += tail  # what rings past the end continues at the start: no seam
    return _norm(loop, 0.7)


def _own(kind: str, name: str) -> Path | None:
    return next((resolve_asset(kind, f) for f in list_assets(kind) if f.lower().startswith(name) and f.lower().endswith(AUDIO)), None)


def _made(name: str, make: Callable[[], np.ndarray]) -> Path:
    p = get_settings().voices / "sounds" / f"{name}-v{VERSION}.wav"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{np.random.default_rng().integers(1 << 30)}.wav")
        write_wav(tmp, make(), RATE)
        tmp.rename(p)
    return p


def check(music: str) -> None:
    """Raises if there is no such music. Does not render anything."""
    if not music.startswith("mood:"):
        resolve_asset("music", music)
    elif music.removeprefix("mood:") not in MOODS:
        raise ValueError(f"There is no mood {music.removeprefix('mood:')!r}. Available: {', '.join(MOODS)}")


def music_file(music: str | None) -> Path | None:
    """`music` is a file in assets/music or 'mood:<name>'."""
    if not music:
        return None
    check(music)
    if not music.startswith("mood:"):
        return resolve_asset("music", music)
    mood = music.removeprefix("mood:")
    return _own("music", mood) or _made(f"music-{mood}", lambda: compose(mood))


def _effect(name: str, workdir: Path) -> tuple[np.ndarray, float]:
    own = _own("sfx", name)
    if not own:
        return effect(name)
    wav = workdir / f"sfx-{name}.wav"
    if not wav.exists():
        run(["-v", "error", "-i", str(own), "-t", "4", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(wav)])
    x = read_wav(wav)[0]
    return _norm(x, 0.8), (int(np.abs(x).argmax()) / RATE if name == "riser" else 0.0)


# ---------------------------------------------------------------- the mix

def _db(x: float) -> float:
    return 20 * float(np.log10(max(x, 1e-7)))


def noise_floor(x: np.ndarray) -> tuple[float, float]:
    """-> (level of the quiet parts, level of the speech) in dB"""
    n = RATE // 50
    r = np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    return _db(float(np.percentile(r, 6))), _db(float(np.percentile(r, 85)))


def speech_mask(x: np.ndarray) -> np.ndarray:
    n = RATE // 20
    k = len(x) // n
    r = np.sqrt((x[: k * n].reshape(k, n) ** 2).mean(1))
    return np.repeat(r > max(0.006, 0.12 * float(np.percentile(r, 90))), n)


def mix(narration: Path, seconds: float, out: Path, workdir: Path, *, music: str | None = None, music_volume: float = 0.12, cues: list[Cue] | None = None,
        effects_volume: float = 0.5, game: np.ndarray | None = None, clean: bool = False, cancelled: Check = None, build: bool = False) -> dict:
    """Voice, ducked music, effects and gameplay sound -> one mastered WAV. Returns measurements for quality control."""
    raw, _ = read_wav(narration)
    floor, level = noise_floor(raw)
    denoise = clean and floor > -62 and level - floor < 38  # audible hiss or hum; a clean recording is left alone
    n = int(seconds * RATE)
    chain = "highpass=f=65," + (f"afftdn=nr=16:nf={max(-70, min(-22, floor + 2)):.0f}," if denoise else "")
    chain += "acompressor=threshold=-20dB:ratio=2.5:attack=6:release=140:makeup=1.5"
    voice_wav, bed_wav = workdir / "voice.wav", workdir / "music.wav"
    shape = f"aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=mono,apad,atrim=0:{seconds:.3f}"
    track = music_file(music) if music_volume > 0 else None
    args = ["-v", "error", "-i", str(narration)]
    if track:
        fade = min(0.4 if build else 1.5, seconds / 4)
        graph = (f"[0:a:0]{chain},{shape},asplit[v][key];[1:a:0]aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=mono,atrim=0:{seconds:.3f},"
                 f"afade=t=in:d=0.25,afade=t=out:st={seconds - fade:.3f}:d={fade:.3f}[m];[m][key]sidechaincompress=threshold=0.02:ratio=5:attack=25:release=450[duck]")
        args += ["-stream_loop", "-1", "-i", str(track), "-filter_complex", graph, "-map", "[v]", "-c:a", "pcm_f32le", str(voice_wav), "-map", "[duck]", "-c:a", "pcm_f32le", str(bed_wav)]
    else:
        args += ["-filter_complex", f"[0:a:0]{chain},{shape}[v]", "-map", "[v]", "-c:a", "pcm_f32le", str(voice_wav)]
    run(args, cancelled=cancelled)
    voice = _fit(_read_float(voice_wav), n)
    rms = lambda x: float(np.sqrt((x**2).mean())) if len(x) else 0.0  # noqa: E731
    talk = _fit(speech_mask(voice), n).astype(bool)
    loud = rms(voice[talk]) or 0.1
    total, stats = voice.copy(), {"denoised": denoise, "music": music if track else None, "effects": 0, "music_below_voice_db": None}
    if track:
        bed = _fit(_read_float(bed_wav), n)
        if build:  # from 4 dB below to 4 dB above the average; the last seconds are the loudest
            bed *= 10 ** (np.interp(np.linspace(0, 1, n), [0, 0.6, 0.75, 0.97, 1], [-4, -2, 0, 4, 4]) / 20).astype(np.float32)
        bed *= music_volume / 0.12 * loud * 0.16 / max(1e-6, rms(bed[talk]))  # the default sits 16 dB under the voice, however loud the track is
        end = slice(int(0.8 * n), None) if build and talk[int(0.8 * n):].any() else slice(None)
        lead = _db(loud) - _db(rms(bed[end][talk[end]]))
        if lead < MIN_LEAD_DB:
            bed *= 10 ** ((lead - MIN_LEAD_DB) / 20)
            lead = MIN_LEAD_DB
        stats["music_below_voice_db"] = round(lead, 1)
        total += bed
    if game is not None:
        total += _fit(game, n)
    if effects_volume > 0:
        for c in cues or []:
            x, at = _effect(c.sound, workdir)
            a = int((c.t - at) * RATE)
            x = x[max(0, -a):]
            a = max(0, a)
            x = x[: max(0, n - a)]
            if len(x):
                total[a: a + len(x)] += x * loud * 3.2 * effects_volume * (0.7 if talk[a: a + len(x)].mean() > 0.5 else 1.0)
                stats["effects"] += 1
    edge = int(0.02 * RATE)
    total[:edge] *= np.linspace(0, 1, edge)
    total[-edge:] *= np.linspace(1, 0, edge)
    raw_mix = workdir / "mix.wav"
    write_wav(raw_mix, (total / max(1.0, float(np.abs(total).max()) / 0.98)).astype(np.float32), RATE)
    render.master(raw_mix, out, cancelled, limit=True)
    return stats


def _fit(x: np.ndarray, n: int) -> np.ndarray:
    return x[:n].copy() if len(x) >= n else np.concatenate([x, np.zeros(n - len(x), x.dtype)])


def _read_float(p: Path) -> np.ndarray:
    data = p.read_bytes()
    i = data.index(b"data") + 8
    return np.frombuffer(data[i: i + (len(data) - i) // 4 * 4], np.float32).copy()
