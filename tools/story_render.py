"""FFmpeg renderer for stories: every shot becomes a short near-lossless file, then one pass joins them with captions and sound.

Shots are cached by content, so a caption change or a replaced shot does not render the rest again, and a restart continues where it was.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from config.resources import detect
from config.settings import get_settings
from tools import render, story_captions
from tools.ffmpeg import Cancelled, FFmpegError, MediaInfo, run
from tools.narration import RATE, read_wav, write_wav
from tools.specs import FramingPlan, RenderStyle, Word
from tools.story_specs import SIZE, Shot, StoryStyle

MAX_PUSH = 0.18
Check = Callable[[], bool] | None


@dataclass(frozen=True)
class Source:
    path: Path
    info: MediaInfo


def shot_filter(s: Shot, src: MediaInfo, style: StoryStyle) -> str:
    W, H = SIZE
    n, fps = s.f1 - s.f0, style.fps
    r = W / H
    w, h = (src.height * r, src.height) if src.width / src.height > r else (src.width, src.width / r)
    w, h = int(w / s.punch) // 2 * 2, int(h / s.punch) // 2 * 2
    x = min(max(0, round(src.width * s.cx - w / 2)), src.width - w)
    y = max(0, (src.height - h) // 2)
    f = [f"setpts=PTS-STARTPTS,fps={fps},crop={w}:{h}:{x}:{y},scale={W}:{H}:flags=lanczos,setsar=1"]
    push = min(MAX_PUSH, style.zoom / 100 * n / fps)
    if push > 0.002:  # per-frame perspective, because it moves by fractions of a pixel; crop and zoompan visibly shake
        k = f"(1-1/(1+{push:.5f}*on/{n}))/2"
        f.append(f"perspective=x0='W*{k}':y0='H*{k}':x1='W-W*{k}':y1='H*{k}':x2='W*{k}':y2='H-H*{k}':x3='W-W*{k}':y3='H-H*{k}':interpolation=cubic:eval=frame")
    f.append("tpad=stop_mode=clone:stop_duration=2,format=yuv420p")
    return ",".join(f)


def shot_name(s: Shot, src: Source, style: StoryStyle) -> str:
    key = json.dumps([str(src.path), src.info.size_bytes, s.src, s.f1 - s.f0, s.punch, s.cx, style.zoom, style.fps, bool(style.game_volume)])
    return "shot-" + hashlib.sha256(key.encode()).hexdigest()[:20]


def render_shot(s: Shot, src: Source, style: StoryStyle, folder: Path, cancelled: Check = None) -> Path:
    out = folder / f"{shot_name(s, src, style)}.mp4"
    n, sec = s.f1 - s.f0, (s.f1 - s.f0) / style.fps
    if not out.exists():
        tmp = out.with_suffix(".part.mp4")
        run(["-v", "error", "-ss", f"{s.src:.3f}", "-t", f"{sec + 0.5:.3f}", "-i", str(src.path), "-an", "-vf", shot_filter(s, src.info, style), "-frames:v", str(n),
             "-c:v", "libx264", "-preset", "superfast", "-crf", "13", "-g", "30", "-bf", "0", "-video_track_timescale", "60000",
             "-threads", str(max(1, detect().threads_per_job // 2)), str(tmp)], cancelled=cancelled)
        if not tmp.exists() or tmp.stat().st_size < 1000:
            raise FFmpegError(f"no picture at {s.src:.1f}s of {src.path.name}")
        tmp.rename(out)
    wav = out.with_suffix(".wav")
    if style.game_volume and src.info.has_audio and not wav.exists():
        tmp = out.with_suffix(".part.wav")
        run(["-v", "error", "-ss", f"{s.src:.3f}", "-t", f"{sec:.3f}", "-i", str(src.path), "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(tmp)], cancelled=cancelled)
        tmp.rename(wav)
    return out


def render_shots(shots: list[Shot], sources: dict[str, Source], style: StoryStyle, folder: Path,
                 progress: Callable[[float], None] | None = None, cancelled: Check = None) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    failed = threading.Event()
    stop = lambda: failed.is_set() or bool(cancelled and cancelled())  # noqa: E731

    def one(s: Shot) -> Path:
        if stop():
            raise Cancelled("cancelled")
        return render_shot(s, sources[s.video], style, folder, stop)

    unique = list({shot_name(s, sources[s.video], style): s for s in shots}.values())
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(one, s) for s in unique]
        try:
            for i, j in enumerate(jobs):
                j.result()
                if progress:
                    progress((i + 1) / len(jobs))
        except BaseException:
            failed.set()
            real = next((e for j in jobs if j.done() and (e := j.exception()) and not isinstance(e, Cancelled)), None)
            if real:
                raise real from None
            raise
    return [folder / f"{shot_name(s, sources[s.video], style)}.mp4" for s in shots]


def _sound(narration: Path, files: list[Path], shots: list[Shot], style: StoryStyle, seconds: float, workdir: Path, cancelled: Check) -> Path:
    """Narration, optional gameplay sound and music, levelled to the platform's loudness."""
    voice = narration
    if style.game_volume:
        x, _ = read_wav(narration)
        bed = np.zeros(int(seconds * RATE), np.float32)
        ramp = int(0.02 * RATE)
        for f, s in zip(files, shots):
            wav = f.with_suffix(".wav")
            if not wav.exists():
                continue
            g, _ = read_wav(wav)
            a = int(s.f0 / style.fps * RATE)
            g = g[: max(0, min(len(g), len(bed) - a))].copy()
            if len(g) > 2 * ramp:
                g[:ramp] *= np.linspace(0, 1, ramp)
                g[-ramp:] *= np.linspace(1, 0, ramp)
                bed[a: a + len(g)] = g
        level = lambda v: float(np.sqrt((v[np.abs(v) > 0.003] ** 2).mean())) if (np.abs(v) > 0.003).any() else 0.0  # noqa: E731
        if (b := level(bed)):
            bed *= level(x) / b * style.game_volume  # relative to the voice, however loud the game was recorded
            bed[: len(x)] += x[: len(bed)]
            peak = float(np.abs(bed).max())
            voice = workdir / "voice-game.wav"
            write_wav(voice, bed / max(1.0, peak / 0.98), RATE)
    r = render.RenderRequest(voice, MediaInfo(seconds, 0, 0, style.fps, True, "", 0), 0, seconds, RenderStyle(music=style.music, music_volume=style.music_volume),
                             FramingPlan(mode="fit"), [], workdir, workdir)
    return render.build_audio(r, cancelled)


def assemble(shots: list[Shot], files: list[Path], words: list[Word], narration: Path, frames: int, style: StoryStyle, workdir: Path, output: Path,
             progress: Callable[[float], None] | None = None, cancelled: Check = None) -> str:
    """Join the shots, burn in the captions, add the sound. -> the caption script"""
    workdir.mkdir(parents=True, exist_ok=True)
    seconds = frames / style.fps
    audio = _sound(narration, files, shots, style, seconds, workdir, cancelled)
    ass = story_captions.build(words, frames, style)
    (workdir / "captions.ass").write_text(ass, encoding="utf-8")
    if not (workdir / "fonts").exists():
        shutil.copytree(get_settings().assets_dir / "fonts", workdir / "fonts")
    (workdir / "shots.txt").write_text("".join(f"file '{f.resolve()}'\n" for f in files))  # names are hashes in our own folder
    res = detect()

    def attempt(enc: str) -> None:
        pre = ["-vaapi_device", "/dev/dri/renderD128"] if enc == "h264_vaapi" else []
        last = "format=nv12,hwupload" if enc == "h264_vaapi" else "format=yuv420p"
        run(["-v", "error", *pre, "-f", "concat", "-safe", "0", "-i", "shots.txt", "-i", audio.name, "-filter_complex",
             f"[0:v:0]fps={style.fps},setpts=N/({style.fps}*TB),ass=captions.ass:fontsdir=fonts,{last}[v]", "-map", "[v]", "-map", "1:a:0", "-frames:v", str(frames),
             *render.encoder_args(enc, seconds, res.threads_per_job), "-r", str(style.fps), "-c:a", "aac", "-b:a", "192k", "-t", f"{seconds:.3f}",
             "-movflags", "+faststart", "-map_metadata", "-1", "out.mp4"], duration=seconds, progress=progress, cancelled=cancelled, cwd=workdir)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(workdir / "out.mp4", output)

    try:
        attempt(res.video_encoder)
    except FFmpegError:
        if res.video_encoder == "libx264":
            raise
        attempt("libx264")  # a busy or missing GPU must not fail the video
    return ass
