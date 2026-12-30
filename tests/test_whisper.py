"""Real Whisper and real diarization on synthetic speech: nothing about the audio is pre-seeded."""
import shutil

import pytest
from sqlalchemy import select

from agent import memory, service
from config.settings import get_settings
from database.models import Analysis, Clip
from database.session import session_scope
from tests.fixture import LINES
from tools.speech import diarization_available, word_error_rate
from workers import pipeline

pytestmark = [pytest.mark.slow, pytest.mark.whisper]


def test_real_speech_pipeline(podcast):
    src, truth, _ = podcast
    get_settings().qc_retranscribe = True
    path = get_settings().uploads / "spoken.mp4"
    shutil.copy(src, path)
    v = service.register_video("telegram:42", path, "server")
    j, _ = service.create_job("telegram:42", "telegram", "42", v.id, memory.build_plan("telegram:42", {"clip_count": 1, "min_seconds": 10, "max_seconds": 30}))
    pipeline.run(j.id)
    j = service.get_job("telegram:42", j.id)
    with session_scope() as s:
        data = {a.kind.split(":")[0]: a.data for a in s.scalars(select(Analysis))}
        clip = s.scalar(select(Clip).where(Clip.job_id == j.id))
    heard = data["transcript"]["words"]
    wer = word_error_rate(" ".join(l for _, l in LINES), " ".join(w["text"] for w in heard))
    print("WER", round(wer, 3), "|", " ".join(w["text"] for w in heard))
    first = next(w for w in heard if w["text"].lower().startswith("welcome"))
    last = next(w for w in reversed(heard) if w["text"].lower().startswith("morning"))
    print("timing error", round(first["start"] - truth[0].start, 2), round(last["end"] - truth[-1].end, 2))
    print("speakers", sorted({t[2] for t in data["speakers"]["v"]}) if diarization_available() else "off", "turns", len(data.get("speakers", {}).get("v", [])))
    print(j.status, j.error, clip and (clip.title, clip.score, clip.quality["technical"]))
    assert j.status == "completed" and clip.status == "done"
    assert wer < 0.2  # espeak's robotic voice; real speech does better
    assert abs(first["start"] - truth[0].start) < 0.5 and abs(last["end"] - truth[-1].end) < 0.7
    assert clip.quality["technical"]["caption_wer"] < 0.25
