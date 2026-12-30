"""What is in the gameplay: usable stretches between cuts, sampled moments, and picture sheets for Claude."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from tools import vision
from tools.ffmpeg import extract_wav, load_wav, read_frames
from tools.story_specs import SIZE, Moment

MAX_MOMENTS = 120       # per video
TILE = (162, 288)
PER_SHEET = (10, 3)     # columns, rows
UNUSABLE = {"black", "still", "menu", "loading"}
Check = Callable[[], bool] | None


def visible_part(w: int, h: int) -> tuple[int, int]:
    """Size of the centred 9:16 window that ends up on screen."""
    r = SIZE[0] / SIZE[1]
    return (round(h * r), h) if w / h > r else (w, round(w / r))


def _rank(v: np.ndarray) -> np.ndarray:
    return v.argsort().argsort() / max(1, len(v) - 1) if len(v) else v


def analyse(src: Path, info, workdir: Path, progress: Callable[[float], None] | None = None, cancelled: Check = None) -> dict:
    """Local, free analysis. -> {"cuts", "moments"} ready for the database cache."""
    tell = progress or (lambda f: None)
    proxy = workdir / f"{src.stem[:40]}-proxy.mp4"
    vision.make_proxy(src, proxy, width=640, fps=12, duration=info.duration, progress=lambda f: tell(f * 0.6), cancelled=cancelled)
    cuts = vision.detect_cuts(proxy)
    tell(0.75)
    motion = np.array(vision.activity(proxy) or [0.0])  # one value per half second
    loud = np.zeros(len(motion))
    if info.has_audio:
        wav = workdir / "game.wav"
        extract_wav(src, wav, cancelled=cancelled)
        got = np.array(vision.loudness_curve(load_wav(wav)))[: len(loud)]
        loud[: len(got)] = got
        wav.unlink()
    m_rank, l_rank = _rank(motion), _rank(loud)
    edges = [0.0, *cuts, info.duration]
    n = max(1, min(MAX_MOMENTS, int(info.duration)))
    step = info.duration / n
    picks = []
    for i in range(n):  # the liveliest instant of every slice, so a long recording is not sampled blindly
        lo, hi = int(i * step * 2), max(int(i * step * 2) + 1, int((i + 1) * step * 2))
        part = m_rank[lo:hi] + 0.3 * l_rank[lo:hi]
        picks.append(min(info.duration - 0.05, (lo + (int(part.argmax()) if len(part) and step > 1.5 else (hi - lo) // 2)) / 2 + 0.25))
    h = int(640 * info.height / info.width) // 2 * 2
    cw, ch = visible_part(640, h)
    x0, y0 = (640 - cw) // 2, (h - ch) // 2
    wanted, moments, k = sorted(set(round(p, 2) for p in picks)), [], 0
    tiles = []
    for i, f in enumerate(read_frames(proxy, width=640, height=h, fps=12)):
        while k < len(wanted) and i / 12 >= wanted[k] - 0.04:
            t = wanted[k]
            k += 1
            view = f[y0: y0 + ch, x0: x0 + cw]
            j = min(len(motion) - 1, int(t * 2))
            around = motion[max(0, j - 1): j + 2]
            light = float(view.mean() / 255)
            kind = "black" if light < 0.03 else "still" if len(motion) > 2 and around.max() < 0.0012 else "gameplay"
            a = max(e for e in edges if e <= t)
            b = min(e for e in edges if e > t)
            moments.append(dict(t=t, a=round(a, 3), b=round(b, 3), motion=round(float(m_rank[j]), 3), loud=round(float(l_rank[j]), 3), light=round(light, 3),
                                kind=kind, look=[round(float(v), 2) for v in cv2.resize(view, (4, 6), interpolation=cv2.INTER_AREA).ravel() / 255]))
            tiles.append(cv2.resize(view, TILE, interpolation=cv2.INTER_AREA))
        if k >= len(wanted):
            break
    if cancelled and cancelled():
        from tools.ffmpeg import Cancelled

        raise Cancelled("cancelled")
    proxy.unlink()
    np.save(workdir / f"tiles-{src.stem[:40]}.npy", np.array(tiles, np.uint8))
    tell(1.0)
    return {"cuts": cuts, "moments": moments}


def tiles_for(src: Path, info, moments: list[dict], workdir: Path) -> list[np.ndarray]:
    """Pictures of the moments: kept from the analysis, or read again when that came from the cache."""
    kept = workdir / f"tiles-{src.stem[:40]}.npy"
    if kept.exists() and len(t := np.load(kept)) == len(moments):
        return list(t)
    h = 360
    w = int(h * info.width / info.height) // 2 * 2
    cw, ch = visible_part(w, h)
    out = []
    for m in moments:
        f = next(iter(read_frames(src, width=w, height=h, start=m["t"], duration=0.4)), None)
        f = np.zeros((h, w, 3), np.uint8) if f is None else f
        out.append(cv2.resize(f[(h - ch) // 2: (h + ch) // 2, (w - cw) // 2: (w + cw) // 2], TILE, interpolation=cv2.INTER_AREA))
    return out


def sheets(tiles: list[np.ndarray], first: int = 1) -> list[bytes]:
    """Numbered contact sheets as JPEG."""
    cols, rows = PER_SHEET
    out = []
    for s in range(0, len(tiles), cols * rows):
        part = tiles[s: s + cols * rows]
        page = np.zeros((-(-len(part) // cols) * TILE[1], cols * TILE[0], 3), np.uint8)
        for i, t in enumerate(part):
            y, x = i // cols * TILE[1], i % cols * TILE[0]
            page[y: y + TILE[1], x: x + TILE[0]] = t
            label = str(first + s + i)
            cv2.rectangle(page, (x, y), (x + 12 + 15 * len(label), y + 28), (0, 0, 0), -1)
            cv2.putText(page, label, (x + 5, y + 21), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", page, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            raise RuntimeError("could not encode a contact sheet")
        out.append(buf.tobytes())
    return out


def to_moments(video: str, data: dict, notes: list[dict] | None) -> list[Moment]:
    out = []
    for i, m in enumerate(data["moments"]):
        n = (notes or [])[i] if notes and i < len(notes) else {}
        kind = m["kind"] if m["kind"] in UNUSABLE else n.get("kind", "gameplay")
        interest = n["interest"] if "interest" in n else 3 + 4 * m["motion"] + 2 * m["loud"]
        out.append(Moment(**(m | {"video": video, "kind": kind, "what": n.get("what", ""), "interest": interest})))
    return out
