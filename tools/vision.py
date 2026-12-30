"""Computer vision: scene cuts, visual activity, face tracking, active speaker, smart crop paths."""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from config.settings import get_settings
from tools.ffmpeg import Cancelled, read_frames, run
from tools.specs import OUTPUT_SIZE, CropKey, FramingPlan, RenderStyle

log = logging.getLogger(__name__)
FACE_MODEL = "face_detection_yunet.onnx"
SAMPLE_FPS = 8.0
MOUTH = (32, 20)


# ---------------------------------------------------------------- whole-video analysis

def make_proxy(src: Path, dst: Path, *, width: int, fps: float, start: float = 0, duration: float | None = None, **kw) -> None:
    """Small copy for analysis, so the (possibly 4K) source is decoded once."""
    tmp = dst.with_suffix(".tmp.mp4")
    run([*(["-ss", f"{start:.3f}"] if start else []), "-i", str(src), *(["-t", f"{duration:.3f}"] if duration else []),
         "-an", "-vf", f"fps={fps},scale={width}:-2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", str(tmp)], **kw)
    tmp.rename(dst)


def detect_cuts(path: Path) -> list[float]:
    """Hard-cut timestamps (seconds) using PySceneDetect's adaptive detector."""
    from scenedetect import AdaptiveDetector, detect

    return [round(s.seconds if hasattr(s, "seconds") else s.get_seconds(), 3) for s, _ in detect(str(path), AdaptiveDetector())[1:]]


def activity(proxy: Path, fps: float = 2.0) -> list[float]:
    """Mean absolute frame difference (0..1), one value per 1/fps seconds."""
    out, prev = [], None
    for f in read_frames(proxy, width=160, height=90, fps=fps, gray=True):
        cur = f.astype(np.int16)
        out.append(0.0 if prev is None else float(np.abs(cur - prev).mean() / 255))
        prev = cur
    return [round(v, 4) for v in out]


def loudness_curve(audio: np.ndarray, sr: int = 16000, step: float = 0.5) -> list[float]:
    """RMS per step in dBFS: peaks hint at laughter, emphasis and emotion."""
    n = int(sr * step)
    if len(audio) < n:
        return []
    rms = np.sqrt((audio[: len(audio) // n * n].reshape(-1, n) ** 2).mean(1) + 1e-10)
    return [round(float(v), 1) for v in 20 * np.log10(rms)]


# ---------------------------------------------------------------- faces

@dataclass
class Face:
    box: tuple[float, float, float, float]  # x, y, w, h (fractions of the frame)
    mouth: np.ndarray | None = None

    @property
    def cx(self) -> float:
        return self.box[0] + self.box[2] / 2

    @property
    def cy(self) -> float:
        return self.box[1] + self.box[3] / 2


@dataclass
class Track:
    id: int
    faces: dict[int, Face] = field(default_factory=dict)  # sample index -> face
    motion: dict[int, float] = field(default_factory=dict)  # sample index -> mouth movement


def faces_available() -> bool:
    return (get_settings().models_dir / FACE_MODEL).exists()


@lru_cache(maxsize=4)
def _detector(w: int, h: int):
    return cv2.FaceDetectorYN.create(str(get_settings().models_dir / FACE_MODEL), "", (w, h), 0.7, 0.3, 200)


def detect_faces(frame: np.ndarray) -> list[Face]:
    h, w = frame.shape[:2]
    _, res = _detector(w, h).detect(frame)
    faces = []
    for r in res if res is not None else []:
        x, y, bw, bh = (float(v) for v in r[:4])
        if bh < 0.05 * h:  # background faces
            continue
        mx, my = float(r[10] + r[12]) / 2, float(r[11] + r[13]) / 2
        mw, mh = bw * 0.6, bh * 0.32
        x0, y0 = int(max(0, mx - mw / 2)), int(max(0, my - mh / 2))
        patch = frame[y0 : int(my + mh / 2), x0 : int(mx + mw / 2)]
        mouth = cv2.resize(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), MOUTH).astype(np.float32) if patch.size else None
        faces.append(Face((x / w, y / h, bw / w, bh / h), mouth))
    return faces


def _mouth_motion(a: Face, b: Face) -> float:
    if a.mouth is None or b.mouth is None:
        return 0.0
    # brightness-normalised so lighting changes don't read as speech
    x, y = ((m - m.mean()) / (m.std() + 8) for m in (a.mouth, b.mouth))
    return float(np.abs(x - y).mean())


def build_tracks(samples: list[list[Face]], cut_samples: set[int]) -> list[Track]:
    tracks: list[Track] = []
    live: list[Track] = []
    for i, faces in enumerate(samples):
        if i in cut_samples:
            live = []
        live = [t for t in live if i - max(t.faces) <= SAMPLE_FPS]  # allow 1 s of missed detections
        pairs = sorted(((abs(t.faces[max(t.faces)].cx - f.cx) + abs(t.faces[max(t.faces)].cy - f.cy), ti, fi)
                        for ti, t in enumerate(live) for fi, f in enumerate(faces)))
        used_t, used_f = set(), set()
        for d, ti, fi in pairs:
            t, f = live[ti], faces[fi]
            if ti in used_t or fi in used_f or d > max(0.08, 1.2 * f.box[2]):
                continue
            prev = max(t.faces)
            if prev == i - 1:
                t.motion[i] = _mouth_motion(t.faces[prev], f)
            t.faces[i] = f
            used_t.add(ti), used_f.add(fi)
        for fi, f in enumerate(faces):
            if fi not in used_f:
                t = Track(len(tracks), {i: f})
                tracks.append(t)
                live.append(t)
    return [t for t in tracks if len(t.faces) >= 3]


def active_track(tracks: list[Track], n: int, turns: list[tuple[float, float, int]], cuts: set[int]) -> list[int | None]:
    """Track to show at each sample. Decided per speaking turn: whose mouth moves most while someone talks."""
    bounds = sorted({0, n, *cuts, *(min(n, max(0, round(t * SAMPLE_FPS))) for s, e, _ in turns for t in (s, e))})
    choice: list[int | None] = [None] * n
    min_len = int(1.2 * SAMPLE_FPS)
    merged = [0]
    for b in bounds[1:]:
        if b - merged[-1] >= min_len or b in cuts or b == n:
            merged.append(b)
    # Diarization can be missing or merge two similar voices, so long stretches are re-examined every 2 s.
    step = int(2 * SAMPLE_FPS)
    firm = set(merged) if turns else set()
    merged = sorted({*merged, *(x for a, b in zip(merged, merged[1:]) if b - a >= 2 * step or not turns for x in range(a + step, b - step // 2, step))})
    last: int | None = None
    for a, b in zip(merged, merged[1:]):
        if a in cuts:
            last = None
        scores = {}
        for t in tracks:
            present = [i for i in range(a, b) if i in t.faces]
            if len(present) < 0.3 * (b - a):
                continue
            m = [t.motion[i] for i in present if i in t.motion]
            size = float(np.mean([t.faces[i].box[3] for i in present]))
            scores[t.id] = (float(np.mean(m)) if m else 0.0) + 0.15 * size
        if scores:
            best = max(scores, key=scores.get)
            # hysteresis: only cut to another person when they are clearly the one talking
            # (and even clearer in the middle of what sounds like one person's turn: listeners smile and nod too)
            if last in scores and best != last and scores[best] < (1.25 if a in firm or not turns else 1.6) * scores[last]:
                best = last
            last = best
            choice[a:b] = [best] * (b - a)
    return choice


def crop_size(src_w: int, src_h: int, out: tuple[int, int]) -> tuple[int, int]:
    ar = out[0] / out[1]
    if src_w / src_h > ar:
        w, h = src_h * ar, src_h
    else:
        w, h = src_w, src_w / ar
    return min(src_w, int(w) // 2 * 2), min(src_h, int(h) // 2 * 2)


def crop_path(tracks: list[Track], choice: list[int | None], cuts: set[int], src: tuple[int, int],
              crop: tuple[int, int]) -> list[CropKey]:
    """Hold still like a camera operator, glide when the subject really moves, and cut on speaker/scene changes."""
    (sw, sh), (cw, ch) = src, crop
    by_id = {t.id: t for t in tracks}
    n = len(choice)
    keys: list[CropKey] = []

    def corner(cx: float, cy: float) -> tuple[int, int]:
        x = min(max(cx * sw - cw / 2, 0), sw - cw)
        y = min(max(cy * sh - ch * 0.42, 0), sh - ch)
        return int(x), int(y)

    a = 0
    while a < n:
        b = a + 1
        while b < n and choice[b] == choice[a] and b not in cuts:
            b += 1
        t = by_id.get(choice[a]) if choice[a] is not None else None
        pts = [i for i in range(a, b) if t and i in t.faces]
        if not pts:
            x, y = (keys[-1].x, keys[-1].y) if keys and a not in cuts else corner(0.5, 0.5)
            keys.append(CropKey(t=a / SAMPLE_FPS, x=x, y=y))
        else:
            xs = np.interp(range(a, b), pts, [t.faces[i].cx for i in pts])
            ys = np.interp(range(a, b), pts, [t.faces[i].cy for i in pts])
            travel = np.percentile(xs, 95) - np.percentile(xs, 5)
            if travel * sw < 0.22 * cw:
                x, y = corner(float(np.median(xs)), float(np.median(ys)))
                keys.append(CropKey(t=a / SAMPLE_FPS, x=x, y=y))
            else:
                k = np.hanning(int(1.5 * SAMPLE_FPS) | 1)
                k /= k.sum()
                pad = len(k) // 2
                xs = np.convolve(np.pad(xs, pad, "edge"), k, "valid")
                y0 = corner(0.5, float(np.median(ys)))[1]
                for i, cx in enumerate(xs):
                    keys.append(CropKey(t=(a + i) / SAMPLE_FPS, x=corner(float(cx), 0.5)[0], y=y0))
        a = b
    out = [keys[0]]
    for k in keys[1:]:
        if (k.x, k.y) != (out[-1].x, out[-1].y):
            out.append(k)
    return out


def plan_framing(src: Path, src_size: tuple[int, int], start: float, duration: float, style: RenderStyle, workdir: Path,
                 turns: list[tuple[float, float, int]], cancelled: Callable[[], bool] | None = None) -> FramingPlan:
    """turns are clip-relative."""
    sw, sh = src_size
    cw, ch = crop_size(sw, sh, OUTPUT_SIZE[style.aspect])
    proxy = workdir / "framing.mp4"
    pw = min(640, sw // 2 * 2)
    make_proxy(src, proxy, width=pw, fps=24, start=start, duration=duration, cancelled=cancelled)
    cuts = detect_cuts(proxy)
    centre = [CropKey(t=0, x=(sw - cw) // 2, y=(sh - ch) // 2)]
    plan = FramingPlan(mode="crop", crop_w=cw, crop_h=ch, path=centre, cuts=cuts)
    if style.framing in ("blur", "fit"):
        plan.mode = style.framing
    elif style.framing == "center" or not faces_available():
        pass
    else:
        ph = int(round(pw * sh / sw / 2)) * 2
        samples = []
        for f in read_frames(proxy, width=pw, height=ph, fps=SAMPLE_FPS):
            if cancelled and cancelled():
                raise Cancelled("cancelled")
            samples.append(detect_faces(f))
        n = len(samples)
        cut_samples = {min(n - 1, int(np.ceil(c * SAMPLE_FPS))) for c in cuts if n}
        tracks = build_tracks(samples, cut_samples)
        plan.face_ratio = round(sum(1 for i in range(n) if any(i in t.faces for t in tracks)) / max(1, n), 3)
        narrow = cw * ch < 0.9 * sw * sh  # would cropping lose anything?
        if plan.face_ratio >= 0.3 or (style.framing == "track" and tracks):
            choice = active_track(tracks, n, turns, cut_samples)
            plan.path = _align_to_cuts(crop_path(tracks, choice, cut_samples, src_size, (cw, ch)), cuts)
            plan.speakers_seen = len({c for c in choice if c is not None})
        elif style.framing == "auto" and narrow:
            plan.mode = "blur"
    proxy.unlink(missing_ok=True)
    return plan


def _align_to_cuts(path: list[CropKey], cuts: list[float]) -> list[CropKey]:
    """Samples are 1/8 s apart; move a jump onto the exact scene cut so there is no flash of wrong framing."""
    for k in path:
        c = min(cuts, key=lambda c: abs(c - k.t), default=None)
        if c is not None and abs(c - k.t) <= 1.01 / SAMPLE_FPS:
            k.t = c
    return path


def contact_sheet(clip: Path, duration: float, out: Path, frames: int = 4, height: int = 480) -> bytes:
    """A strip of evenly spaced frames as one JPEG, for the visual review."""
    from tools.ffmpeg import probe

    info = probe(clip)
    w = int(height * info.width / info.height) // 2 * 2
    imgs = []
    for i in range(frames):
        t = duration * (i + 0.5) / frames if i else min(0.5, duration / 4)
        f = next(iter(read_frames(clip, width=w, height=height, start=t, duration=0.5)), None)
        if f is not None:
            imgs.append(f)
    ok, buf = cv2.imencode(".jpg", np.hstack(imgs), [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise RuntimeError("could not encode contact sheet")
    out.write_bytes(buf.tobytes())
    return buf.tobytes()
