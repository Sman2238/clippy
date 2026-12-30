"""Measured (not guessed) quality checks on a finished clip."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from config.settings import get_settings
from tools.captions import caption_text
from tools.ffmpeg import extract_wav, load_wav, probe, read_frames, run
from tools.render import TARGET_LUFS
from tools.specs import OUTPUT_SIZE, FramingPlan, RenderStyle
from tools.speech import transcribe, word_error_rate
from tools.vision import detect_faces, faces_available


class Issue(BaseModel):
    code: str
    detail: str
    penalty: float


class TechnicalReport(BaseModel):
    issues: list[Issue] = []
    loudness_lufs: float | None = None
    true_peak_db: float | None = None
    black_seconds: float = 0
    frozen_seconds: float = 0
    longest_silence: float = 0
    caption_wer: float | None = None
    face_visible: float | None = None

    @property
    def score(self) -> float:
        return max(0.0, round(10 - sum(i.penalty for i in self.issues), 1))


def _num(pattern: str, text: str) -> list[float]:
    return [float(x) for x in re.findall(pattern, text)]


def check(clip: Path, duration: float, style: RenderStyle, framing: FramingPlan, ass: str, workdir: Path,
          has_speech: bool, cancelled: Callable[[], bool] | None = None) -> TechnicalReport:
    rep = TechnicalReport()

    def issue(code: str, detail: str, penalty: float) -> None:
        rep.issues.append(Issue(code=code, detail=detail, penalty=penalty))

    info = probe(clip)
    if (info.width, info.height) != OUTPUT_SIZE[style.aspect]:
        issue("size", f"{info.width}x{info.height}", 5)
    if abs(info.duration - duration) > 0.35:
        issue("duration", f"expected {duration:.1f}s, got {info.duration:.1f}s", 4)
    log = run(["-i", str(clip), "-filter_complex",
               "[0:v]scale=320:-2,blackdetect=d=0.15:pix_th=0.08,freezedetect=n=0.0005:d=3[v];"
               "[0:a]silencedetect=n=-45dB:d=1.2,ebur128=peak=true[a]", "-map", "[v]", "-map", "[a]", "-f", "null", "-"], cancelled=cancelled)
    rep.black_seconds = round(sum(_num(r"black_duration:([\d.]+)", log)), 2)
    rep.frozen_seconds = round(sum(_num(r"freeze_duration: ([\d.]+)", log)), 2)
    rep.longest_silence = max(_num(r"silence_duration: ([\d.]+)", log), default=0.0)
    summary = log[log.rfind("Summary:"):]
    rep.loudness_lufs = next(iter(_num(r"I:\s+(-?[\d.]+) LUFS", summary)), None)
    rep.true_peak_db = next(iter(_num(r"Peak:\s+(-?[\d.]+) dBFS", summary)), None)
    if rep.black_seconds > 0.3:
        issue("black_frames", f"{rep.black_seconds}s of black", min(4, 1 + rep.black_seconds))
    if rep.frozen_seconds > 0.5 * duration:
        issue("frozen_video", f"picture is still for {rep.frozen_seconds:.0f}s", 1)
    if rep.longest_silence > 2.5:
        issue("dead_air", f"{rep.longest_silence:.1f}s of silence", min(3, rep.longest_silence / 2))
    if has_speech and style.normalize_audio and rep.loudness_lufs is not None and abs(rep.loudness_lufs - TARGET_LUFS) > 3:
        issue("loudness", f"{rep.loudness_lufs} LUFS (target {TARGET_LUFS:g})", 1)
    if rep.true_peak_db is not None and rep.true_peak_db > 0:
        issue("clipping", f"peak {rep.true_peak_db} dBFS", 1.5)
    if framing.cuts:
        if framing.cuts[0] < 0.4:
            issue("flash_at_start", f"scene cut {framing.cuts[0]:.2f}s after the start", 1.5)
        if duration - framing.cuts[-1] < 0.4:
            issue("flash_at_end", f"scene cut {duration - framing.cuts[-1]:.2f}s before the end", 1.5)
    if faces_available() and framing.mode == "crop" and framing.face_ratio >= 0.3:
        w = 360
        h = int(w * info.height / info.width) // 2 * 2
        seen = total = 0
        for f in read_frames(clip, width=w, height=h, fps=2):
            total += 1
            seen += any(-0.02 <= x and x + bw <= 1.02 for x, _, bw, _ in (fc.box for fc in detect_faces(f)))
        rep.face_visible = round(seen / max(1, total), 2)
        if rep.face_visible < 0.6 * framing.face_ratio:
            issue("speaker_out_of_frame", f"a full face is visible in only {rep.face_visible:.0%} of frames", 3)
    if has_speech and get_settings().qc_retranscribe and style.captions != "none":
        wav = workdir / "qc.wav"
        extract_wav(clip, wav, cancelled=cancelled)
        heard, _ = transcribe(load_wav(wav), get_settings().whisper_language, cancelled=cancelled)
        wav.unlink()
        rep.caption_wer = round(word_error_rate(caption_text(ass), " ".join(w.text for w in heard)), 3)
        if rep.caption_wer > 0.25:
            issue("caption_mismatch", f"{rep.caption_wer:.0%} of caption words differ from a second listen", min(3, rep.caption_wer * 5))
    return rep
