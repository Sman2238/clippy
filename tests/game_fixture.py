"""Synthetic third-person "gameplay" with known scenes, a frozen menu and a black stretch."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

STORY = """So Kevin was three hours into this run, and he had NO idea what was waiting behind that door. A creeper dropped from the ceiling, and he panicked.
He threw his last grenade, but it bounced right back at him! Then the music stopped, and the whole castle went dark. What happened next?"""


def _espeak(text: str, out: Path) -> None:
    subprocess.run(["espeak-ng", "-v", "en-us", "-s", "165", "-w", str(out), text], check=True)


def speech_mp3(text: str) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        _espeak(text, Path(d) / "a.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-i", f"{d}/a.wav", f"{d}/a.mp3"], check=True)
        return (Path(d) / "a.mp3").read_bytes()


def narrate(out: Path) -> list:
    """Phrases joined with 0.3 s pauses. Words inside a phrase are placed by length, phrase starts are exact."""
    from tools.narration import RATE, read_wav, write_wav
    from tools.specs import Word

    audio, words, t = [np.zeros(int(0.06 * RATE), np.float32)], [], 0.06
    for part in re.findall(r"[^.,!?]+[.,!?]", STORY.replace("\n", " ")):
        w = out.with_suffix(".p.wav")
        _espeak(part.strip(), w)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(w), "-ar", str(RATE), "-ac", "1", str(out)], check=True)
        x, _ = read_wav(out)
        w.unlink()
        loud = np.flatnonzero(np.abs(x) > 0.02)
        x = x[loud[0]: loud[-1]]
        sec, toks = len(x) / RATE, part.split()
        at = np.cumsum([0] + [len(k) + 1 for k in toks]) / sum(len(k) + 1 for k in toks)
        words += [Word(text=k, start=round(t + a * sec, 3), end=round(t + b * sec, 3)) for k, a, b in zip(toks, at, at[1:])]
        audio += [x, np.zeros(int(0.3 * RATE), np.float32)]
        t += sec + 0.3
    write_wav(out, np.concatenate(audio), RATE)
    return words


def _scene(k: int, W: int, H: int) -> np.ndarray:
    """A wide panorama the camera pans across."""
    rng = np.random.default_rng(k)
    sky, ground = [np.array(cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0], float)
                   for h, s, v in (((k * 23) % 180, 150, 230), ((k * 23 + 60) % 180, 170, 130))]
    img = np.empty((H, W * 2, 3), np.uint8)
    img[: H // 2] = sky
    img[H // 2:] = ground
    for _ in range(60):
        x, w, h = int(rng.integers(0, W * 2 - 100)), int(rng.integers(30, 140)), int(rng.integers(40, H // 2))
        c = tuple(int(v) for v in rng.integers(20, 255, 3))
        y = H // 2 + int(rng.integers(0, H // 6))
        cv2.rectangle(img, (x, y - h), (x + w, y), c, -1)
        cv2.rectangle(img, (x + 8, y - h + 8), (x + w - 8, y - h + 24), (240, 240, 200), -1)
    return img


def build(out: Path, scenes: list[int], seconds: float = 5, fps: int = 30, size=(1280, 720), menu: bool = False, black: bool = False, sound: bool = True) -> None:
    W, H = size
    total = len(scenes) * seconds + 3 * menu + 2 * black
    beep = "aevalsrc='0.2*sin(2*PI*110*t)*(0.4+0.6*lt(mod(t,2),0.3))':s=44100" if sound else None
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                          *(["-f", "lavfi", "-t", str(total), "-i", beep, "-c:a", "aac"] if sound else []), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
                          "-pix_fmt", "yuv420p", "-g", "60", str(out)], stdin=subprocess.PIPE)
    for k in scenes:
        world = _scene(k, W, H)
        n = int(seconds * fps)
        for i in range(n):
            x = int((W - 1) * i / n)
            f = world[:, x: x + W].copy()
            bob = int(12 * np.sin(i / 3))
            cv2.rectangle(f, (W // 2 - 40, H // 2 + 20 + bob), (W // 2 + 40, H // 2 + 180 + bob), (40, 40, 220), -1)  # the player
            cv2.circle(f, (W // 2, H // 2 - 10 + bob), 42, (170, 200, 240), -1)
            p.stdin.write(f.tobytes())
    if menu:
        f = np.full((H, W, 3), 60, np.uint8)
        cv2.putText(f, "PAUSED", (W // 2 - 160, H // 2), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 6)
        for _ in range(3 * fps):
            p.stdin.write(f.tobytes())
    if black:
        for _ in range(2 * fps):
            p.stdin.write(bytes(W * H * 3))
    p.stdin.close()
    assert p.wait() == 0


def story_lines(words: int, seed: int) -> list[str]:
    """Simple English sentences with `words` words in total, different for every seed."""
    rng = np.random.default_rng(seed)
    pick = lambda xs: xs[int(rng.integers(len(xs)))]  # noqa: E731
    who, place, thing = pick(["Kevin", "Laura", "Oscar", "Sophie"]), pick(["castle", "harbor", "tunnel", "forest", "station"]), pick(["lantern", "mirror", "ladder", "engine", "compass"])
    verbs = ["opened", "followed", "carried", "dropped", "painted", "repaired", "borrowed", "counted", "buried", "traded"]
    nouns = ["window", "bridge", "ticket", "blanket", "hammer", "garden", "letter", "pocket", "candle", "bottle", "rocket", "basket", "monkey", "planet", "button"]
    out = [f"{who} joined the {place} server at midnight."]
    left = words - len(out[0].split())
    while left > 0:
        s = f"{who} {pick(verbs)} the {pick(nouns)} near the {thing} and {pick(verbs)} a {pick(nouns)}.".split()
        if left - len(s) < 4:
            s = (s[:-1] + [s[-1].rstrip(".")] + ["and", "then", "everything", "went", "dark", "inside", "that", "old", place, "again"])[: left] if left > len(s) else s[:left]
        out.append(" ".join(s).rstrip(".") + ".")
        left -= len(s)
    return out
