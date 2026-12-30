"""Builds a synthetic two-person "podcast" with known words, speakers, faces and a scene cut."""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np

from tools.specs import Word

LINES = [
    (1, "Welcome back to the show everybody."),
    (1, "Today we are talking about why most small businesses fail in the first year."),
    (2, "Thanks for having me, I have been looking forward to this one."),
    (2, "The biggest mistake I ever made cost me forty thousand dollars in a single weekend."),
    (1, "Wait, forty thousand dollars in one weekend?"),
    (2, "Yes, and the crazy part is that it was completely avoidable."),
    (2, "I hired three people before I had a single paying customer."),
    (1, "So what should people do instead?"),
    (2, "Sell first, build second, and hire last."),
    (2, "If nobody will pay you today, a bigger team will not fix it tomorrow."),
    (1, "That is the best advice I have heard all year."),
    (2, "Write it on the wall above your desk and read it every morning."),
]
VOICE = {1: ["-v", "en-us", "-p", "35"], 2: ["-v", "en-gb+f3", "-p", "70"]}


def build(out: Path, size=(1280, 720), fps=25) -> tuple[list[Word], list[tuple[float, float, int]]]:
    from skimage import data

    tmp = out.parent
    audio, words, turns, sr = [], [], [], 22050
    t = 0.4
    audio.append(np.zeros(int(0.4 * sr), np.int16))
    for i, (spk, line) in enumerate(LINES):
        wav = tmp / f"line{i}.wav"
        subprocess.run(["espeak-ng", *VOICE[spk], "-s", "155", "-w", str(wav), line], check=True)
        with wave.open(str(wav)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        wav.unlink()
        loud = np.flatnonzero(np.abs(x) > 300)
        x = x[loud[0] : loud[-1]]
        dur = len(x) / sr
        tokens = line.split()
        weights = np.cumsum([0] + [len(k) + 1 for k in tokens]) / sum(len(k) + 1 for k in tokens)
        words += [Word(text=k, start=round(t + a * dur, 3), end=round(t + b * dur - 0.02, 3), speaker=spk)
                  for k, a, b in zip(tokens, weights, weights[1:])]
        turns.append((t, t + dur, spk))
        gap = np.zeros(int(0.45 * sr), np.int16)
        audio += [x, gap]
        t += dur + 0.45
    total = t
    with wave.open(str(tmp / "a.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes((np.concatenate(audio) * 0.4).astype(np.int16).tobytes())
    W, H = size
    face = cv2.resize(cv2.cvtColor(data.astronaut(), cv2.COLOR_RGB2BGR)[0:300, 60:360], (440, 440))
    rng = np.random.default_rng(1)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                          "-i", str(tmp / "a.wav"), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                          "-t", f"{total:.3f}", str(out)], stdin=subprocess.PIPE)
    n = int(total * fps)
    cut = int(n * 0.6)  # the background changes completely here
    for i in range(n):
        now = i / fps
        img = np.empty((H, W, 3), np.uint8)
        img[:] = (70, 45, 30) if i < cut else (90, 140, 170)
        img[::40] = 200
        speaking = next((s for a, b, s in turns if a <= now < b), None)
        for spk, x0 in ((1, 80), (2, 760)):
            f = face if spk == 1 else face[:, ::-1]
            f = f.copy()
            if speaking == spk:  # flicker stands in for lip movement over the mouth area
                mx = 238 if spk == 1 else 440 - 238
                f[190:215, mx - 24 : mx + 24] = rng.integers(40, 200, (1, 1, 3))
            img[200:640, x0 : x0 + 440] = f
        p.stdin.write(img.tobytes())
    p.stdin.close()
    assert p.wait() == 0
    (tmp / "a.wav").unlink()
    return words, turns
