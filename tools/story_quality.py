"""Checks a finished story video: sync, sound, captions, black or frozen pictures, pacing. Findings name the shots to replace."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from config.settings import get_settings
from tools import story_captions, timeline
from tools.ffmpeg import extract_wav, load_wav, probe, read_frames, run
from tools.narration import silences
from tools.quality import _num
from tools.render import TARGET_LUFS
from tools.specs import Word
from tools.speech import transcribe, word_error_rate
from tools.story_render import Source
from tools.story_specs import SIZE, Shot, StorySpec

Check = Callable[[], bool] | None
MAX_SYNC_ERROR = 0.1


class StoryIssue(BaseModel):
    code: str
    detail: str
    penalty: float
    shots: list[int] = []  # 0-based


class StoryReport(BaseModel):
    issues: list[StoryIssue] = []
    audio_offset: float | None = None     # sound in the file against the narration, seconds
    caption_error: float | None = None    # caption start against the voice starting after a pause, 90th percentile, seconds
    captions_visible: float | None = None
    caption_wer: float | None = None
    loudness_lufs: float | None = None
    true_peak_db: float | None = None
    longest_silence: float = 0
    pacing: dict = {}

    @property
    def score(self) -> float:
        return max(0.0, round(10 - sum(i.penalty for i in self.issues), 1))


def dull_shots(shots: list[Shot], sources: dict[str, Source], fps: int, cancelled: Check = None) -> list[int]:
    """Shots whose footage is black or frozen. Looks at the source, because the slow zoom hides a frozen picture."""
    bad = []
    for i, s in enumerate(shots):
        if cancelled and cancelled():
            break
        frames = [f.astype(np.int16) for f in read_frames(sources[s.video].path, width=160, height=90, fps=6, start=s.src, duration=(s.f1 - s.f0) / fps, gray=True)]
        if not frames or np.mean([f.mean() for f in frames]) < 0.03 * 255 or (len(frames) > 2 and max(np.abs(b - a).mean() for a, b in zip(frames, frames[1:])) < 0.0012 * 255):
            bad.append(i)
    return bad


def _offset(a: np.ndarray, b: np.ndarray, rate: int = 16000, reach: float = 0.6) -> float:
    """Seconds by which b is later than a, from their loudness envelopes."""
    hop = rate // 200
    env = lambda x: np.sqrt((x[: len(x) // hop * hop].reshape(-1, hop) ** 2).mean(1))  # noqa: E731
    x, y = env(a), env(b)
    n = min(len(x), len(y))
    x, y = x[:n] - x[:n].mean(), y[:n] - y[:n].mean()
    lags = range(-int(reach * 200), int(reach * 200) + 1)
    return max(lags, key=lambda k: float(np.dot(x[max(0, -k): n - max(0, k)], y[max(0, k): n - max(0, -k)]))) / 200


def _visible(clip: Path, spec: StorySpec, files: list[Path]) -> float | None:
    """Share of sampled words that really are in the picture: the finished frame is compared with the same frame before captions."""
    plan = story_captions.schedule(spec.words, spec.frames, spec.style)
    if not plan:
        return None
    w, h = SIZE[0] // 4, SIZE[1] // 4
    y = spec.style.caption_y / 100 * h
    band = slice(max(0, int(y - 0.06 * h)), int(y + 0.06 * h))
    seen = total = 0
    for f0, f1, *_ in plan[:: max(1, len(plan) // 10)]:
        f = (f0 + f1) // 2
        k = next((i for i, s in enumerate(spec.shots) if s.f0 <= f < s.f1), None)
        if k is None:
            continue
        fps = spec.style.fps
        a = next(iter(read_frames(clip, width=w, height=h, start=f / fps, duration=0.2)), None)
        b = next(iter(read_frames(files[k], width=w, height=h, start=(f - spec.shots[k].f0) / fps, duration=0.2)), None)
        if a is None or b is None:
            continue
        total += 1
        seen += (np.abs(a[band].astype(int) - b[band].astype(int)).max(2) > 60).sum() > 40
    return round(seen / total, 2) if total else None


def check(clip: Path, spec: StorySpec, files: list[Path], narration: Path, workdir: Path, cancelled: Check = None) -> StoryReport:
    rep = StoryReport()
    st, seconds = spec.style, spec.frames / spec.style.fps

    def issue(code: str, detail: str, penalty: float, shots: list[int] | None = None) -> None:
        rep.issues.append(StoryIssue(code=code, detail=detail, penalty=round(penalty, 1), shots=shots or []))

    info = probe(clip)
    if (info.width, info.height) != SIZE:
        issue("size", f"{info.width}x{info.height}", 5)
    if abs(info.duration - seconds) > 0.15:
        issue("duration", f"expected {seconds:.1f}s, got {info.duration:.1f}s", 4)
    log = run(["-i", str(clip), "-filter_complex", "[0:v]scale=320:-2,blackdetect=d=0.06:pix_th=0.08:pic_th=0.95[v];[0:a]silencedetect=n=-45dB:d=0.6,ebur128=peak=true[a]",
               "-map", "[v]", "-map", "[a]", "-f", "null", "-"], cancelled=cancelled)
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]
    if black:
        hit = [i for i, s in enumerate(spec.shots) if any(a * st.fps < s.f1 - 0.5 and b * st.fps > s.f0 + 0.5 for a, b in black)]
        issue("black_frames", f"{sum(b - a for a, b in black):.1f}s of black", min(4, 1.5 + sum(b - a for a, b in black)), hit)
    rep.longest_silence = max(_num(r"silence_duration: ([\d.]+)", log), default=0.0)
    if rep.longest_silence > st.max_pause + 0.8 and not st.music:
        issue("dead_air", f"{rep.longest_silence:.1f}s of silence", 1.5)
    summary = log[log.rfind("Summary:"):]
    rep.loudness_lufs = next(iter(_num(r"I:\s+(-?[\d.]+) LUFS", summary)), None)
    rep.true_peak_db = next(iter(_num(r"Peak:\s+(-?[\d.]+) dBFS", summary)), None)
    if rep.loudness_lufs is None or abs(rep.loudness_lufs - TARGET_LUFS) > 3:
        issue("loudness", f"{rep.loudness_lufs} LUFS (target {TARGET_LUFS:g})", 1.5)
    if rep.true_peak_db is not None and rep.true_peak_db > 0:
        issue("clipping", f"peak {rep.true_peak_db} dBFS", 1.5)

    a16, b16 = workdir / "qc-voice.wav", workdir / "qc-final.wav"
    extract_wav(narration, a16, cancelled=cancelled)
    extract_wav(clip, b16, cancelled=cancelled)
    voice, final = load_wav(a16), load_wav(b16)
    rep.audio_offset = round(_offset(voice, final), 3)
    if abs(rep.audio_offset) > 0.04:
        issue("audio_shift", f"the sound is {rep.audio_offset * 1000:.0f} ms off the captions", 3)
    if st.captions:
        plan = story_captions.schedule(spec.words, spec.frames, st)
        starts = np.array([p[0] / st.fps for p in plan])
        ends = [b for a, b in silences(voice, 16000, 0.12) if 0.1 < b < seconds - 0.3]
        if len(starts) and len(ends) >= 3:
            errors = [float(np.abs(starts - b).min()) for b in ends]
            rep.caption_error = round(float(np.percentile(errors, 75)), 3)
            if rep.caption_error > MAX_SYNC_ERROR:
                issue("caption_sync", f"captions start {rep.caption_error * 1000:.0f} ms away from the voice", 3)
        rep.captions_visible = _visible(clip, spec, files)
        if rep.captions_visible is not None and rep.captions_visible < 0.8:
            issue("captions_missing", f"only {rep.captions_visible:.0%} of the checked words are in the picture", 4)
        if get_settings().qc_retranscribe:
            heard, _ = transcribe(final, get_settings().whisper_language, cancelled=cancelled)
            rep.caption_wer = round(word_error_rate(" ".join(w.text for w in spec.words), " ".join(w.text for w in heard)), 3)
            if rep.caption_wer > 0.3:
                issue("caption_mismatch", f"{rep.caption_wer:.0%} of the caption words differ from a second listen", min(3, rep.caption_wer * 4))
    a16.unlink()
    b16.unlink()

    rep.pacing = timeline.stats(spec.shots, st.fps)
    lo, hi = timeline.bounds(st.shot_seconds)
    if rep.pacing["longest"] > hi * 1.4 or rep.pacing["shortest"] < 0.3 or not 0.6 < rep.pacing["average"] / st.shot_seconds < 1.6:
        issue("pacing", f"shots last {rep.pacing['shortest']}–{rep.pacing['longest']}s, on average {rep.pacing['average']}s (wanted {st.shot_seconds:g}s)", 1)
    joined = [i + 1 for i, (p, q) in enumerate(zip(spec.shots, spec.shots[1:]))
              if p.video == q.video and p.punch == q.punch and abs(p.src + (p.f1 - p.f0) / st.fps - q.src) < 0.25]
    if len(joined) > 0.15 * len(spec.shots):
        issue("invisible_cuts", f"{len(joined)} cuts continue the same picture", 1, joined)
    return rep


def moved(words: list[Word], by: float) -> list[Word]:
    return [w.model_copy(update={"start": max(0.0, round(w.start + by, 3)), "end": max(0.03, round(w.end + by, 3))}) for w in words]
