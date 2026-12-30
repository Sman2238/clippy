"""The whole job, in-process: real ffmpeg, OpenCV and PostgreSQL; only Claude's answers are scripted."""
import json
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from agent import memory, service
from config.settings import get_settings
from database.models import Clip, Job, Notification
from database.session import session_scope
from tools.ffmpeg import probe
from workers import pipeline, recovery

O = "telegram:42"


def job(video, kind="clips", extra=None, **over):
    plan = memory.build_plan(O, {"clip_count": 2, "min_seconds": 10, "max_seconds": 30} | over)
    return service.create_job(O, "telegram", "42", video.id, plan, "test", kind, extra)[0]


def outbox():
    with session_scope() as s:
        return list(s.scalars(select(Notification).order_by(Notification.id)))


def test_clips_end_to_end(video, fakes):
    memory.remember(O, "preference", "output_folder", "podcasts")
    memory.remember(O, "rule", "tone", "avoid swearing")
    digest = Path(video.path).read_bytes()
    j = job(video)
    pipeline.run(j.id)
    j = service.get_job(O, j.id)
    assert j.status == "completed", j.error
    assert [c.status for c in j.clips] == ["done", "done"]
    for c in j.clips:
        info = probe(Path(c.path))
        assert (info.width, info.height) == (1080, 1920) and abs(info.duration - (c.end - c.start)) < 0.35
        assert "podcasts" in c.path and json.loads(Path(c.path).with_suffix(".json").read_text())["title"] == c.title
        assert c.quality["technical"]["issues"] == [] and c.quality["framing"] == "crop"
    a, b = j.clips
    assert a.end <= b.start or b.end <= a.start  # the overlapping candidate was dropped
    notes = outbox()
    assert [bool(n.clip_id) for n in notes] == [True, True, False] and "finished: 2 clips" in notes[-1].body and "AI cost" in notes[-1].body
    assert Path(video.path).read_bytes() == digest  # the original is untouched
    assert not (get_settings().processing / j.id).exists()
    prompts = [json.dumps(r) for r in fakes.claude_requests]
    assert "avoid swearing" in prompts[0] and '"type": "image"' in prompts[-1]


def test_weak_clip_is_corrected_then_kept_if_better(video, fakes):
    fakes.reviews = [dict(hook=3, ending=2, context=4, problem="unfinished", new_last_sentence=5)]
    j = job(video, clip_count=1)
    pipeline.run(j.id)
    c = service.get_job(O, j.id).clips[0]
    assert c.renders == 2 and c.status == "done" and c.candidate["last_sentence"] == 5 and c.score >= 6.5


def test_hopeless_clips_are_held_back(video, fakes):
    get_settings().qc_max_corrections = 0
    fakes.reviews = [dict(hook=1, ending=1, context=1)] * 5
    j = job(video)
    pipeline.run(j.id)
    j = service.get_job(O, j.id)
    assert j.status == "completed" and {c.status for c in j.clips} == {"rejected"}
    assert len(outbox()) == 1 and "held them back" in outbox()[0].body


def test_rerender_changes_style_and_keeps_the_old_version(video):
    get_settings().qc_enabled = False
    j = job(video, clip_count=1)
    pipeline.run(j.id)
    old = service.get_job(O, j.id).clips[0]
    r = job(video, "rerender", {"clip_id": old.id, "start_shift": -2.0, "end_shift": -3.0}, aspect="1:1", captions="box")
    pipeline.run(r.id)
    new = service.get_job(O, r.id).clips[0]
    assert probe(Path(new.path)).width == probe(Path(new.path)).height == 1080 and Path(old.path).exists()
    assert (new.end - new.start) == pytest.approx(old.end - old.start - 1, abs=0.01)


def test_duplicates_and_limits(video):
    a, b = job(video), job(video)
    assert a.id == b.id
    get_settings().max_active_jobs_per_user = 1
    with pytest.raises(service.UserError, match="active jobs"):
        job(video, clip_count=3)
    assert pipeline.claim(a.id) and pipeline.claim(a.id) is None  # a second delivery of the same message does nothing


def test_racing_duplicate_submissions_create_one_job(video):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as ex:
        ids = {f.id for f in ex.map(lambda _: job(video), range(8))}
    assert len(ids) == 1


def test_cancel_stops_ffmpeg_quickly_and_retry_resumes(video, fakes):
    j = job(video)
    t = threading.Thread(target=pipeline.run, args=(j.id,))
    t.start()
    fakes.wait(lambda: service.get_job(O, j.id).progress > 67, 60, "rendering")
    began = time.time()
    service.cancel_job(O, j.id)
    t.join(20)
    assert not t.is_alive() and time.time() - began < 12
    assert service.get_job(O, j.id).status == "cancelled"
    calls = len(fakes.claude_requests)
    service.retry_job(O, j.id)
    get_settings().qc_enabled = False
    pipeline.run(j.id)
    assert service.get_job(O, j.id).status == "completed"
    assert len(fakes.claude_requests) == calls  # selection was not paid for twice


def test_unusable_source_fails_once_with_a_clear_message(tmp_path):
    bad = get_settings().uploads / "bad.mp4"
    bad.write_bytes(b"nope")
    j, _ = service.create_job(O, "telegram", "42", "bad.mp4", memory.build_plan(O, {}))
    pipeline.run(j.id)
    j = service.get_job(O, j.id)
    bad.unlink()
    assert j.status == "failed" and "not a readable video" in j.error and j.attempts == 1


def test_crashes_are_retried_then_reported(video, monkeypatch):
    monkeypatch.setattr(pipeline.Runner, "analyse", lambda self: 1 / 0)
    monkeypatch.setattr(pipeline, "enqueue", lambda *a, **k: None)
    j = job(video)
    for expected in ("queued", "queued", "failed"):
        pipeline.run(j.id)
        assert service.get_job(O, j.id).status == expected
    assert "kept failing" in outbox()[-1].body


def test_stale_worker_loses_its_job_and_cannot_overwrite(video):
    j = job(video)
    old = pipeline.Runner(*pipeline.claim(j.id))
    with session_scope() as s:
        s.get(Job, j.id).heartbeat_at = None
    assert recovery.recover() == [j.id]
    assert pipeline.claim(j.id)
    with pytest.raises(pipeline.LostOwnership):
        old.checkpoint(handled=99)


def test_crash_loop_is_stopped(video):
    j = job(video)
    for _ in range(3):
        assert pipeline.claim(j.id)
        recovery.recover(startup=True)
    assert service.get_job(O, j.id).status == "failed" and "3 times in a row" in outbox()[-1].body


def test_silent_video_uses_visual_highlights(fakes, tmp_path):
    import subprocess

    p = get_settings().uploads / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=24", "-an", str(p)], check=True)
    v = service.register_video(O, p, "server")
    j = job(v, clip_count=1, min_seconds=6, max_seconds=10)
    pipeline.run(j.id)
    j = service.get_job(O, j.id)
    assert j.status == "completed", j.error
    assert not fakes.claude_requests and 6 <= j.clips[0].end - j.clips[0].start <= 10
    with session_scope() as s:
        assert s.scalar(select(Clip.quality).where(Clip.job_id == j.id))["framing"] == "blur"
