"""The edit itself: where to cut, and which piece of gameplay goes where. Pure and deterministic: same input, same edit."""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass

import numpy as np

from tools.footage import UNUSABLE
from tools.specs import Word
from tools.story_specs import MIN_SHOT, Cue, Moment, Sentence, Shot

PAD = 0.12            # stay this far away from cuts in the footage
SAME_VIEW = 6.0       # seconds of source time within which two shots look like one continuing scene


@dataclass(frozen=True)
class Line:
    """A short phrase of the narration: the unit that footage is matched to."""
    index: int
    first: int
    last: int
    start: float
    end: float
    text: str


def phrases(words: list[Word], most: int = 9, least: int = 3) -> list[Line]:
    out: list[Line] = []
    a = 0
    for i, w in enumerate(words):
        n, last = i - a + 1, i == len(words) - 1
        stop = bool(re.search(r"[.!?…][\"'”’)]*$", w.text)) or (n >= least and bool(re.search(r"[,;:—–-]$", w.text)))
        pause = not last and words[i + 1].start - w.end > 0.35
        if last or stop or pause or n >= most:
            out.append(Line(len(out), a, i, words[a].start, w.end, " ".join(x.text for x in words[a: i + 1])))
            a = i + 1
    return out


def bounds(target: float) -> tuple[float, float]:
    return max(MIN_SHOT, target * 0.53), max(target * 1.9, MIN_SHOT * 2)


def plan_cuts(words: list[Word], frames: int, fps: int, target: float, pace: list[tuple[float, float, float]] | None = None) -> list[int]:
    """Frame numbers of all cuts including 0 and the end. Cuts fall exactly where a word appears, preferably a new phrase.
    `pace` slows (>1) or quickens (<1) stretches of the story: (start, end, factor)."""
    lo, hi = bounds(target)
    widest = max([1.0, *(p[2] for p in pace or [])])

    def factor(f: int) -> float:
        return next((k for a, b, k in pace or [] if a <= f / fps < b), 1.0)

    points: dict[int, float] = {0: 0.0, frames: 0.0}
    for i, w in enumerate(words):
        f = round(w.start * fps)
        if not 0 < f < frames:
            continue
        prev = words[i - 1] if i else None
        bonus = 0.0
        if prev:
            bonus = 0.5 if re.search(r"[.!?…]", prev.text[-2:]) else 0.25 if re.search(r"[,;:—–]", prev.text[-1:]) else 0.0
            bonus += 0.15 if w.start - prev.end > 0.12 else 0
            bonus -= 0.1 if prev.text.lower() in ("a", "an", "the", "of", "to", "in", "and") else 0
        points[f] = max(points.get(f, -9), bonus)
    marks = sorted(points)
    for a, b in zip(marks, marks[1:]):  # silence longer than a shot still needs cuts
        gap = (b - a) / fps
        for k in range(1, math.ceil(gap / hi)):
            points[a + round((b - a) * k / math.ceil(gap / hi))] = -0.3
    marks = sorted(points)
    n = len(marks)
    cost, back = [math.inf] * n, [0] * n
    cost[0] = 0
    for j in range(1, n):
        for i in range(j - 1, -1, -1):
            d = (marks[j] - marks[i]) / fps
            if d > hi * widest * 1.6 and cost[j] < math.inf:
                break
            k = factor(marks[i])
            c = math.log(d / (target * k)) ** 2 * 2.2 - points[marks[j]]
            c += 40 * max(0, max(MIN_SHOT, lo * min(1, k)) - d) + 25 * max(0, d - hi * max(1, k))
            if cost[i] + c < cost[j]:
                cost[j], back[j] = cost[i] + c, i
    out, j = [frames], n - 1
    while j:
        j = back[j]
        out.append(marks[j])
    return out[::-1]


def _unlike(a: list[float], b: list[float]) -> float:
    """0 = same picture, 1 = clearly different."""
    return min(1.0, float(np.abs(np.array(a) - np.array(b)).mean()) / 0.16) if a and b else 1.0


class Library:
    """Remembers what has been shown, so nothing is repeated while there is something fresh left."""

    def __init__(self, moments: list[Moment], durations: dict[str, float], banned: list[tuple[str, float, float]], seen: list[tuple[str, float, float]] | None = None):
        self.seen = seen or []
        self.moments, self.durations, self.banned = moments, durations, banned
        self.used: dict[str, list[tuple[float, float, int]]] = {v: [] for v in durations}

    def free(self, video: str, s: float, e: float) -> bool:
        return not any(v == video and s < b and e > a for v, a, b in self.banned)

    def familiar(self, video: str, s: float, e: float) -> int:
        """In how many earlier videos this stretch was shown."""
        return sum(v == video and min(e, b) - max(s, a) > 0.3 * (e - s) for v, a, b in self.seen)

    def repeats(self, video: str, s: float, e: float, now: int) -> tuple[int, float]:
        """-> (how often most of this stretch was shown, shots since the last time)"""
        n, since = 0, math.inf
        for a, b, when in self.used[video]:
            if min(e, b) - max(s, a) > 0.15 * (e - s):
                n += 1
                since = min(since, now - when)
        return n, since

    def starts(self, m: Moment, length: float) -> list[float]:
        lo, hi = m.a + (PAD if m.a > 0 else 0), min(m.b, self.durations[m.video]) - PAD - length
        if hi < lo:
            return []
        return sorted({round(min(hi, max(lo, m.t + d)), 2) for d in (-0.5 * length, -length, 0, 0.8 * length, -1.8 * length)})


def assign(cuts: list[int], fps: int, lines: list[Line], moments: list[Moment], wanted: dict[int, list[int]], durations: dict[str, float],
           seed: int = 1, banned: list[tuple[str, float, float]] | None = None, keep: dict[int, Shot] | None = None,
           seen: list[tuple[str, float, float]] | None = None, tied: frozenset[int] | set[int] = frozenset()) -> list[Shot]:
    """Pick footage for every shot. `wanted` maps a line to its best moments; `keep` pins shots that must not change;
    `tied` lines have pictures made for them, which belong there and nowhere else."""
    keep = keep or {}
    good = [i for i, m in enumerate(moments) if m.kind not in UNUSABLE] or [i for i, m in enumerate(moments) if m.kind != "black"] or list(range(len(moments)))
    lib, rng = Library(moments, durations, banned or [], seen), random.Random(seed)
    taste = [rng.random() * 0.5 for _ in moments]
    match = {ln: {m: (8.0 if ln in tied else 3.4) - (0.1 if ln in tied else 0.35) * r for r, m in enumerate(ms)} for ln, ms in wanted.items()}
    promised: dict[int, int] = {}  # moment -> the line that wants it most
    for ln, ms in sorted(wanted.items()):
        for m in ms[:2]:
            promised.setdefault(m, ln)
    for sh in keep.values():
        lib.used[sh.video].append((sh.src, sh.src + (sh.f1 - sh.f0) / fps, 0))
    spans = list(zip(cuts, cuts[1:]))
    out: list[Shot] = []
    recent: list[list[float]] = []
    for i, (f0, f1) in enumerate(spans):
        length = (f1 - f0) / fps
        mid = (f0 + f1) / 2 / fps
        line = next((ln.index for ln in lines if mid < ln.end + 0.2), lines[-1].index if lines else 0)
        if i in keep:
            out.append(keep[i].model_copy(update={"f0": f0, "f1": f1}))
            near = min(moments, key=lambda m: (m.video != keep[i].video, abs(m.t - keep[i].src)))
            recent = [near.look, *recent][:4]
            continue
        best: tuple[float, int, float, int] | None = None
        for strict in (True, False):
            for mi in good:
                m = moments[mi]
                options = lib.starts(m, length) if strict else [round(max(0.0, min(durations[m.video] - length - 0.05, m.t - length / 2)), 2)]
                for s in options:
                    if not lib.free(m.video, s, s + length):
                        continue
                    n, since = lib.repeats(m.video, s, s + length, i)
                    score = match.get(line, {}).get(mi, 0.0) + m.interest * 0.12 + 0.4 * m.motion + taste[mi]
                    score -= 5.0 * n + (6.0 / max(1, since) if n else 0)
                    score -= min(2.4, 1.2 * lib.familiar(m.video, s, s + length))
                    if mi in promised and promised[mi] > line:
                        score -= 1.0
                    if out and out[-1].video == m.video and abs(s - out[-1].src) < SAME_VIEW:
                        score -= 2.2
                    if recent:
                        score -= 1.6 * (1 - _unlike(m.look, recent[0])) + 0.5 * sum(1 - _unlike(m.look, r) for r in recent[1:])
                    if best is None or score > best[0]:
                        best = (score, mi, s, n)
            if best:
                break
        if best is None:  # every bit of footage is banned: better a known flaw than no video
            m = moments[good[i % len(good)]]
            best = (0.0, good[i % len(good)], max(0.0, min(durations[m.video] - length, m.t)), 1)
        _, mi, s, n = best
        m = moments[mi]
        lib.used[m.video].append((s, s + length, i))
        # footage that has to come back gets a different camera: closer, and off to one side
        punch, cx = [(1.0, 0.5), (1.28, 0.42), (1.28, 0.58), (1.5, 0.5), (1.14, 0.38), (1.14, 0.62)][n % 6]
        out.append(Shot(f0=f0, f1=f1, video=m.video, src=s, line=line, punch=punch, cx=cx, reuse=n, what=m.what))
        recent = [m.look, *recent][:4]
    return out


def stats(shots: list[Shot], fps: int) -> dict:
    d = np.array([(s.f1 - s.f0) / fps for s in shots])
    return {"shots": len(shots), "average": round(float(d.mean()), 2), "shortest": round(float(d.min()), 2), "longest": round(float(d.max()), 2),
            "reused": sum(s.reuse > 0 for s in shots), "most_repeats": max((s.reuse for s in shots), default=0) + 1}


PACE = {"setup": 1.15, "build": 0.95, "reveal": 1.1, "twist": 0.8, "punchline": 1.1, "calm": 1.6}


def spans(sentences: list[Sentence], words: list[Word], end: float) -> list[tuple[float, float]]:
    """When each sentence is spoken. The words are the script's own, so counting them is exact."""
    out, i = [], 0
    for x in sentences:
        n = sum(bool(re.search(r"\w", t)) for t in x.text.split())
        a = words[min(i, len(words) - 1)].start
        i += n
        out.append((a, words[i].start if i < len(words) else end))
    return out


def cues(sentences: list[Sentence], when: list[tuple[float, float]]) -> list[Cue]:
    return [Cue(t=round(a, 3), sound=x.sound) for x, (a, _) in zip(sentences, when) if x.sound]


def direct(shots: list[Shot], fps: int, sentences: list[Sentence], when: list[tuple[float, float]]) -> list[Shot]:
    """Camera moves that follow the story: push in while it builds, pull back when it breathes, one strong entrance on a reveal or twist."""
    out, last = [], -99.0
    for i, s in enumerate(shots):
        t = s.f0 / fps
        k = next((j for j, (a, b) in enumerate(when) if a - 0.05 <= t + 0.02 < b), len(when) - 1)
        beat = sentences[k].beat
        first = abs(t - when[k][0]) < 0.35 and (i == 0 or shots[i - 1].f0 / fps < when[k][0] - 0.05)
        enter = "cut"
        if i and first and t - last > 4:
            enter = "flash" if beat == "twist" and t - last > 9 else "snap" if beat in ("reveal", "twist", "punchline") else "cut"
            last = t if enter != "cut" else last
        move = "out" if beat == "calm" or (beat == "setup" and i % 2) else "in"
        out.append(s.model_copy(update={"move": move, "enter": enter}))
    return out


def follow(cuts: list[int], fps: int, when: list[tuple[float, float]], spots: dict[int, tuple[str, float, float]], banned: list[tuple[str, float, float]], whats: list[str],
           crops: tuple[tuple[float, float], ...] = ((1.0, 0.5), (1.22, 0.5), (1.08, 0.46), (1.32, 0.54))) -> dict[int, Shot]:
    """A shot generated for a sentence plays in order while the sentence is spoken. Cuts inside it change the distance, like a second camera.
    -> {number of the cut: shot}; stretches that were found faulty are left to `assign`."""
    out, inside = {}, dict.fromkeys(spots, 0)
    for i, (f0, f1) in enumerate(zip(cuts, cuts[1:])):
        length, mid = (f1 - f0) / fps, (f0 + f1) / 2 / fps
        k = next((j for j, (_, b) in enumerate(when) if mid < b), len(when) - 1)
        if k not in spots:
            continue
        video, a, b = spots[k]
        spoken = max(0.1, when[k][1] - when[k][0])
        src = a + max(0.0, f0 / fps - when[k][0]) * min(1.0, (b - a) / spoken)  # a shot that is a little short overlaps itself slightly
        src = round(max(a, min(src, b - length)), 3)
        n, inside[k] = inside[k], inside[k] + 1
        if any(v == video and min(e, src + length) - max(s, src) > 0.05 for v, s, e in banned):
            continue
        punch, cx = crops[n % len(crops)]
        out[i] = Shot(f0=f0, f1=f1, video=video, src=src, line=0, punch=punch, cx=cx, what=whats[k][:200])
    return out
