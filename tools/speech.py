"""Speech: Whisper transcription with word timing, speaker diarization, sentence building."""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np

from config.resources import detect
from config.settings import get_settings
from tools.ffmpeg import Cancelled
from tools.specs import Sentence, Word

log = logging.getLogger(__name__)
SR = 16000
CHUNK_S = 600
SEG_MODEL = "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"
EMB_MODEL = "wespeaker_en_voxceleb_resnet34_LM.onnx"


@lru_cache(maxsize=1)
def _whisper():
    from faster_whisper import WhisperModel

    r = detect()
    log.info("loading whisper %s on %s (%s)", r.whisper_model, r.whisper_device, r.whisper_compute_type)
    return WhisperModel(r.whisper_model, device=r.whisper_device, compute_type=r.whisper_compute_type,
                        cpu_threads=r.threads_per_job, download_root=str(get_settings().models_dir / "whisper"))


# a piece Whisper emitted without a leading space that starts like the middle of a number or contraction
_CONTINUES = re.compile(r"^[,.:%'’\-/](?=\w)|^%$")


def quiet_splits(audio: np.ndarray, chunk_s: float = CHUNK_S, slack_s: float = 15) -> list[tuple[int, int]]:
    """Split long audio at the quietest instant near each boundary, so no word is cut in half."""
    n, out, pos = len(audio), [], 0
    hop = SR // 10
    while n - pos > (chunk_s + slack_s) * SR:
        lo, hi = int(pos + (chunk_s - slack_s) * SR), int(pos + (chunk_s + slack_s) * SR)
        win = audio[lo:hi]
        frames = win[: len(win) // hop * hop].reshape(-1, hop)
        energy = np.convolve((frames**2).mean(1), np.ones(3) / 3, "same")
        cut = lo + int(energy.argmin()) * hop + hop // 2
        out.append((pos, cut))
        pos = cut
    return [*out, (pos, n)]


def transcribe(audio: np.ndarray, language: str | None = None, on_segment: Callable[[float], None] | None = None,
               cancelled: Callable[[], bool] | None = None) -> tuple[list[Word], str]:
    segments, info = _whisper().transcribe(audio, language=language, word_timestamps=True, vad_filter=True,
                                           beam_size=5, condition_on_previous_text=False)
    words: list[Word] = []
    for seg in segments:  # lazy generator: work happens here
        if cancelled and cancelled():
            raise Cancelled("cancelled")
        for w in seg.words or []:
            if words and _CONTINUES.match(w.word):  # "$40" + ",000": one word on screen, not two
                prev = words[-1]
                prev.text, prev.end = prev.text + w.word, round(max(w.end, prev.end), 3)
            elif w.word.strip():
                words.append(Word(text=w.word.strip(), start=round(w.start, 3), end=round(max(w.end, w.start + 0.02), 3),
                                  prob=round(w.probability, 3)))
        if on_segment:
            on_segment(seg.end)
    return words, info.language


def transcribe_long(audio: np.ndarray, checkpoint_dir: Path, progress: Callable[[float], None] | None = None,
                    cancelled: Callable[[], bool] | None = None) -> tuple[list[Word], str]:
    """Each ~10-minute chunk is saved when done, so a restart loses at most one chunk of work."""
    words: list[Word] = []
    language = get_settings().whisper_language
    for i, (a, b) in enumerate(quiet_splits(audio)):
        ck = checkpoint_dir / f"transcript-{i:03d}-{a}-{b}.json"
        if ck.exists():
            data = json.loads(ck.read_text())
        else:
            part, lang = transcribe(audio[a:b], language, cancelled=cancelled,
                                    on_segment=lambda t, a=a: progress and progress(min(1.0, (a / SR + t) * SR / len(audio))))
            data = {"language": lang, "words": [w.model_dump() for w in part]}
            tmp = ck.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.rename(ck)
        if data["words"]:
            language = language or data["language"]
        for w in data["words"]:
            w = Word(**w)
            w.start, w.end = round(w.start + a / SR, 3), round(w.end + a / SR, 3)
            words.append(w)
    return words, language or "unknown"


def diarization_available() -> bool:
    m = get_settings().models_dir
    return get_settings().diarization_enabled and (m / SEG_MODEL).exists() and (m / EMB_MODEL).exists()


def diarize(audio: np.ndarray, progress: Callable[[float], None] | None = None) -> list[tuple[float, float, int]]:
    """Who spoke when: [(start, end, speaker_number)]. Runs locally on CPU."""
    import sherpa_onnx as so

    m, threads = get_settings().models_dir, detect().threads_per_job
    cfg = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(m / SEG_MODEL)), num_threads=threads),
        embedding=so.SpeakerEmbeddingExtractorConfig(model=str(m / EMB_MODEL), num_threads=threads),
        clustering=so.FastClusteringConfig(num_clusters=-1, threshold=0.8), min_duration_on=0.3, min_duration_off=0.5)

    def cb(done: int, total: int) -> int:
        if progress and total:
            progress(done / total)
        return 0

    result = so.OfflineSpeakerDiarization(cfg).process(audio, callback=cb).sort_by_start_time()
    names: dict[int, int] = {}
    return [(round(s.start, 2), round(s.end, 2), names.setdefault(s.speaker, len(names) + 1)) for s in result]


def assign_speakers(words: list[Word], turns: list[tuple[float, float, int]]) -> None:
    j = 0
    for w in words:
        while j < len(turns) and turns[j][1] < w.start - 30:
            j += 1
        best, best_ov = None, 0.0
        for s, e, spk in turns[j:]:
            if s > w.end:
                break
            ov = min(e, w.end) - max(s, w.start)
            if ov > best_ov:
                best, best_ov = spk, ov
        w.speaker = best
    for i, w in enumerate(words):  # fill tiny gaps from the previous word
        if w.speaker is None and i:
            w.speaker = words[i - 1].speaker


_END = re.compile(r"[.!?…。！？]['\"”’)\]]*$")
_ABBR = re.compile(r"^(mr|mrs|ms|dr|prof|st|vs|etc|e\.g|i\.e|jr|sr|no|[a-z])\.$", re.I)


def build_sentences(words: list[Word], max_words: int = 45, long_pause: float = 1.2) -> list[Sentence]:
    out: list[Sentence] = []
    start = 0

    def flush(end: int, complete: bool) -> None:
        nonlocal start
        ws = words[start : end + 1]
        votes = [w.speaker for w in ws if w.speaker is not None]
        out.append(Sentence(index=len(out), start=ws[0].start, end=ws[-1].end, text=" ".join(w.text for w in ws),
                            speaker=max(set(votes), key=votes.count) if votes else None,
                            first_word=start, last_word=end, complete=complete))
        start = end + 1

    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else None
        terminal = bool(_END.search(w.text)) and not _ABBR.match(w.text)
        if nxt is None or terminal:
            flush(i, terminal)
        elif nxt.start - w.end > long_pause or i - start + 1 >= max_words:
            flush(i, False)
        elif nxt.speaker != w.speaker and nxt.start - w.end > 0.3:
            flush(i, False)
    return out


def _norm(text: str) -> list[str]:
    return [t for t in (re.sub(r"[^\w']", "", x.lower()) for x in text.split()) if t]


def word_error_rate(reference: str, hypothesis: str) -> float:
    r, h = _norm(reference), _norm(hypothesis)
    if not r:
        return 0.0 if not h else 1.0
    prev = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        cur = [i]
        for j, b in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (a != b)))
        prev = cur
    return prev[-1] / len(r)
