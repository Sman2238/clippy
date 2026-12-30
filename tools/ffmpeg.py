"""The only place that launches ffmpeg/ffprobe. Arguments are always lists; no shell is involved."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from config.settings import get_settings


class MediaError(RuntimeError):
    """The media itself is the problem; retrying will not help."""


class FFmpegError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


# Containers we accept. Playlist-like formats (hls, concat, dash) are excluded: they can reference other files/URLs.
ALLOWED_FORMATS = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm", "avi", "mpegts", "mpeg", "flv", "asf"}


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    video_codec: str
    size_bytes: int


def _ratio(v: str | None) -> float:
    try:
        n, _, d = (v or "0/1").partition("/")
        return float(n) / float(d or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe(path: Path) -> MediaInfo:
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_format", "-show_streams", "-of", "json", str(path)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise MediaError("The file could not be read within 60 seconds.") from None
    if r.returncode != 0:
        raise MediaError("This is not a readable video file.")
    data = json.loads(r.stdout)
    fmt = data.get("format", {})
    if not set(fmt.get("format_name", "").split(",")) & ALLOWED_FORMATS:
        raise MediaError(f"Unsupported container format: {fmt.get('format_name', 'unknown')}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise MediaError("The file has no video track.")
    w, h = int(video["width"]), int(video["height"])
    rotation = next((abs(int(float(d["rotation"]))) for d in video.get("side_data_list", []) if "rotation" in d), 0)
    if rotation % 180 == 90:  # ffmpeg auto-rotates on decode, so report display dimensions
        w, h = h, w
    duration = float(fmt.get("duration") or video.get("duration") or 0)
    if duration <= 0 or w <= 0 or h <= 0:
        raise MediaError("The video has no usable duration or dimensions.")
    fps = _ratio(video.get("avg_frame_rate")) or _ratio(video.get("r_frame_rate")) or 25.0
    return MediaInfo(duration, w, h, fps, any(s["codec_type"] == "audio" for s in streams),
                     video.get("codec_name", "?"), int(fmt.get("size") or path.stat().st_size))


def _kill(p: subprocess.Popen) -> None:
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    p.wait()


def run(args: list[str], *, duration: float | None = None, progress: Callable[[float], None] | None = None,
        cancelled: Callable[[], bool] | None = None, cwd: Path | None = None, timeout: int | None = None) -> str:
    """Run ffmpeg, reporting progress 0..1. Returns the stderr log (analysis filters report there)."""
    limit = time.monotonic() + (timeout or get_settings().ffmpeg_timeout_s)
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", *args]
    with tempfile.TemporaryFile("w+", errors="replace") as err:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, cwd=cwd, start_new_session=True)
        os.set_blocking(p.stdout.fileno(), False)
        buf = ""
        try:
            while p.poll() is None:
                if cancelled and cancelled():
                    raise Cancelled("cancelled")
                if time.monotonic() > limit:
                    raise FFmpegError("ffmpeg exceeded its time limit")
                chunk = os.read(p.stdout.fileno(), 65536).decode(errors="replace") if _readable(p) else ""
                if chunk:
                    buf += chunk
                    *lines, buf = buf.split("\n")
                    if progress and duration:
                        for line in lines:
                            k, _, v = line.partition("=")
                            if k == "out_time_us" and v.lstrip("-").isdigit():
                                progress(min(1.0, max(0.0, int(v) / 1e6 / duration)))
        except BaseException:
            _kill(p)
            raise
        finally:
            p.stdout.close()
        err.seek(0)
        log = err.read()
    if p.returncode != 0:
        raise FFmpegError(f"ffmpeg exited with {p.returncode}: {log.strip()[-1500:]}")
    return log


def _readable(p: subprocess.Popen) -> bool:
    import select

    return bool(select.select([p.stdout], [], [], 0.25)[0])


def read_frames(path: Path, *, width: int, height: int, fps: float | None = None, start: float = 0,
                duration: float | None = None, gray: bool = False) -> Iterator[np.ndarray]:
    """Decode to numpy frames through a pipe, so timing matches exactly what the renderer sees."""
    vf = ([f"fps={fps}"] if fps else []) + [f"scale={width}:{height}"]
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *(["-ss", f"{start:.3f}"] if start else []), "-i", str(path),
           *(["-t", f"{duration:.3f}"] if duration else []), "-an", "-vf", ",".join(vf),
           "-f", "rawvideo", "-pix_fmt", "gray" if gray else "bgr24", "pipe:1"]
    shape = (height, width) if gray else (height, width, 3)
    n = int(np.prod(shape))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, bufsize=n)
    try:
        while len(data := p.stdout.read(n)) == n:
            yield np.frombuffer(data, np.uint8).reshape(shape)
    finally:
        _kill(p)
        p.stdout.close()


def encode_jpegs(pictures: Iterator[bytes], out: Path, fps: int) -> None:
    """JPEG pictures -> H.264. The file appears under its name only when it is complete."""
    tmp = out.with_name(f"{out.stem}.part{out.suffix}")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "15",
           "-g", str(fps), "-bf", "0", "-pix_fmt", "yuv420p", "-video_track_timescale", "24000", str(tmp)]
    with tempfile.TemporaryFile("w+", errors="replace") as err:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err, start_new_session=True)
        try:
            for x in pictures:
                p.stdin.write(x)
            p.stdin.close()
            p.wait(timeout=120)
        except BrokenPipeError:
            p.wait()
        except BaseException:
            _kill(p)
            tmp.unlink(missing_ok=True)
            raise
        err.seek(0)
        if p.returncode != 0:
            raise FFmpegError(f"ffmpeg exited with {p.returncode}: {err.read().strip()[-500:]}")
    tmp.rename(out)


def join(parts: list[Path], out: Path, **kw) -> None:
    """Films made by `encode_jpegs`, one after the other, without encoding again."""
    with tempfile.TemporaryDirectory() as d:
        listing = Path(d) / "parts.txt"
        listing.write_text("".join("file '" + str(p.resolve()).replace("'", "'\\''") + "'\n" for p in parts), encoding="utf-8")
        tmp = out.with_name(f"{out.stem}.part{out.suffix}")
        run(["-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(tmp)], **kw)
        tmp.rename(out)


def extract_wav(src: Path, dst: Path, **kw) -> None:
    tmp = dst.with_suffix(".tmp.wav")
    run(["-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)], **kw)
    tmp.rename(dst)


def load_wav(path: Path) -> np.ndarray:
    import wave

    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
