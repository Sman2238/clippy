"""Forced alignment: fits known words to the sound with a CTC speech model. English; nine words in ten land within about one video frame."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from functools import lru_cache

import numpy as np

from config.resources import detect
from config.settings import get_settings
from tools.specs import Word

log = logging.getLogger(__name__)
SR = 16000
MODEL_DIR = "wav2vec2-base-960h"
BIAS = 0.045      # the model reports a letter's centre; measured against speech with known timing
STAR = -1         # "some speech": stands for digits and symbols that have no letters
MIN_LOGPROB = -5.0


def available(language: str | None) -> bool:
    d = get_settings().models_dir / MODEL_DIR
    return language == "en" and (d / "model_quantized.onnx").exists() and (d / "vocab.json").exists()


@lru_cache(maxsize=1)
def _model():
    import onnxruntime as ort

    d = get_settings().models_dir / MODEL_DIR
    o = ort.SessionOptions()
    o.intra_op_num_threads = detect().threads_per_job
    return ort.InferenceSession(str(d / "model_quantized.onnx"), o, providers=["CPUExecutionProvider"]), json.loads((d / "vocab.json").read_text())


def _emissions(x: np.ndarray) -> np.ndarray:
    """Log-probability per 20 ms frame and symbol, plus one last column for STAR."""
    net, _ = _model()
    x = (x - x.mean()) / (x.std() + 1e-7)
    e = net.run(None, {net.get_inputs()[0].name: x[None].astype(np.float32)})[0][0]
    e = e - e.max(1, keepdims=True)
    e = e - np.log(np.exp(e).sum(1, keepdims=True))
    return np.concatenate([e, np.maximum(e[:, 5:].max(1, keepdims=True), -1.5)], 1)


def _letters(text: str, vocab: dict[str, int]) -> list[int]:
    if re.search(r"\d", text):
        return [STAR]
    plain = unicodedata.normalize("NFKD", text.replace("’", "'")).upper()
    return [vocab[c] for c in plain if c.isalpha() and c in vocab or c == "'"] or [STAR]


def _viterbi(em: np.ndarray, seq: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """-> (first frame of every symbol, its log-probability there)"""
    n, m = len(em), len(seq)
    tok = np.array(seq)
    best = np.full(m + 1, -np.inf)
    best[0] = 0
    moved = np.zeros((n, m + 1), bool)
    for t in range(n):
        e = em[t, tok]
        stay = best + np.concatenate([[em[t, 0]], np.maximum(em[t, 0], e)])
        move = np.concatenate([[-np.inf], best[:-1] + e])
        moved[t] = move > stay
        best = np.where(moved[t], move, stay)
    at, j = np.zeros(m, int), m
    for t in range(n - 1, -1, -1):
        if moved[t, j]:
            j -= 1
            at[j] = t
    return at, em[at, tok]


def _groups(words: list[Word], target: float = 12, limit: float = 28) -> list[tuple[int, int]]:
    """Split at pauses so each piece is short enough to align as a whole."""
    out, a = [], 0
    for i in range(1, len(words)):
        length = words[i].start - words[a].start
        if (length > target and words[i].start - words[i - 1].end > 0.12) or length > limit:
            out.append((a, i))
            a = i
    return [*out, (a, len(words))] if words else []


def align(words: list[Word], x: np.ndarray) -> int:
    """Correct start and end of every word in place. -> how many words could not be placed with confidence"""
    _, vocab = _model()
    unsure = 0
    for a, b in _groups(words):
        t0 = max(0.0, words[a].start - 0.35, words[a - 1].end if a else 0.0)
        t1 = min(len(x) / SR, words[b - 1].end + 0.35, words[b].start + 0.05 if b < len(words) else np.inf)
        piece = x[int(t0 * SR): int(t1 * SR)]
        seq, spans = [], []
        for w in words[a:b]:
            if seq:
                seq.append(vocab["|"])
            s = _letters(w.text, vocab)
            spans.append((len(seq), len(seq) + len(s)))
            seq += s
        if len(piece) < SR // 5 or len(piece) / 320 < len(seq) + 2:
            unsure += b - a
            continue
        em = _emissions(piece)
        at, lp = _viterbi(em, seq)
        hop = len(piece) / SR / len(em)
        for w, (i, j) in zip(words[a:b], spans):
            if lp[i:j].mean() < MIN_LOGPROB:
                unsure += 1
                w.prob = min(w.prob, 0.3)
            w.start = round(max(t0, t0 + at[i] * hop - BIAS), 3)
            w.end = round(min(t1, t0 + at[j - 1] * hop + 0.06), 3)
    for p, q in zip(words, words[1:]):
        q.start = max(q.start, round(p.start + 0.03, 3))
        p.end = min(max(p.end, round(p.start + 0.03, 3)), q.start)
    return unsure
