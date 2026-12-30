"""Whole story jobs, in-process: real ffmpeg, OpenCV and PostgreSQL. Claude's answers and the word times are scripted."""
import json
import shutil
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import select

from agent import story_service
from agent.service import UserError, get_job, notify  # noqa: F401
from config.settings import get_settings
from database.models import Notification
from database.session import session_scope
from tools import narration, story_quality, story_render, voice
from tools.ffmpeg import probe, read_frames
from tools.registry import Context, execute
from tools.story_specs import StorySpec
from workers import pipeline

O = "telegram:42"


def call(ctx, name, args):
    return execute(ctx, name, args)[0]


def make(**kw):
    kw.setdefault("changes", {"shot_seconds": 1.2})
    j, created = story_service.create_story(O, "telegram", "42", **kw)
    assert created
    return done(j)


def done(j):
    pipeline.run(j.id)
    j = get_job(O, j.id)
    assert j.status == "completed", j.error
    return j, j.clips[0], StorySpec.model_validate(j.clips[0].spec["story"])


def outbox():
    with session_scope() as s:
        return [n.body for n in s.scalars(select(Notification).order_by(Notification.id))]


def frames(path, fps=2):
    return [f.astype(int) for f in read_frames(Path(path), width=108, height=192, fps=fps)]


def test_story_edit_and_exact_reproduction(gameplay, story_voice, fakes):
    originals = {v.path: Path(v.path).read_bytes() for v in gameplay} | {story_voice.path: Path(story_voice.path).read_bytes()}
    j, c, sp = make()
    info = probe(Path(c.path))
    assert (info.width, info.height, round(info.fps)) == (1080, 1920, 30) and abs(info.duration - c.end) < 0.15 and info.has_audio
    assert c.quality["technical"]["issues"] == [], c.quality
    t = c.quality["technical"]
    assert t["captions_visible"] >= 0.8 and abs(t["audio_offset"]) <= 0.04 and t["caption_error"] < 0.1
    assert {s.video for s in sp.shots} == {v.id for v in gameplay} and sp.title == "The Dragon Run"
    project = json.loads(Path(c.path).with_suffix(".project.json").read_text())
    assert project["story"]["shots"] == c.spec["story"]["shots"] and len(project["video_files"]) == 2
    assert "finished" in outbox()[-1] and not (get_settings().processing / j.id).exists()
    asked = len(fakes.claude_requests)

    # bigger captions: same cut, no new matching, only the final review costs anything
    e, _ = story_service.edit_story(O, "telegram", "42", changes={"caption_size": 150})
    _, c2, sp2 = done(e)
    assert sp2.shots == sp.shots and sp2.words == sp.words and sp2.style.caption_size == 150 and Path(c.path).exists()
    titles = [r["output_config"]["format"]["schema"]["title"] for r in fakes.claude_requests[asked:]]
    assert titles == ["StoryReview"]

    # the first version again, from its saved settings
    r, _ = story_service.edit_story(O, "telegram", "42", c.id)
    _, c3, sp3 = done(r)
    assert sp3 == sp
    a, b = frames(c.path), frames(c3.path)
    assert len(a) == len(b) and max(np.abs(x - y).max() for x, y in zip(a, b)) == 0
    assert max(np.abs(x - y).max() for x, y in zip(a, frames(c2.path))) > 100
    assert all(Path(p).read_bytes() == data for p, data in originals.items())


def test_faster_cuts_replaced_shots_and_reshuffle(gameplay, story_voice, fakes):
    get_settings().qc_enabled = False
    _, c, sp = make(changes={"shot_seconds": 1.6})
    _, _, fast = done(story_service.edit_story(O, "telegram", "42", changes={"shot_seconds": 0.8})[0])
    assert len(fast.shots) > 1.5 * len(sp.shots) and fast.words == sp.words
    _, _, new = done(story_service.edit_story(O, "telegram", "42", c.id, replace_shots=[2, 5])[0])
    assert [i + 1 for i, (a, b) in enumerate(zip(sp.shots, new.shots)) if a != b] == [2, 5]
    _, _, other = done(story_service.edit_story(O, "telegram", "42", c.id, reshuffle=True)[0])
    assert [s.f0 for s in other.shots] == [s.f0 for s in sp.shots] and sum(a.src != b.src for a, b in zip(sp.shots, other.shots)) > len(sp.shots) / 2
    with pytest.raises(UserError, match="no shot 99"):
        story_service.edit_story(O, "telegram", "42", c.id, replace_shots=[99])


def test_script_only_story_uses_the_generated_voice_once(gameplay, fakes, monkeypatch):
    from pydantic import SecretStr

    from tools.specs import Word

    get_settings().qc_enabled = False
    get_settings().openai_api_key = SecretStr("voice-key-123456")
    monkeypatch.setattr(narration, "time_words", lambda x, script, *a, **k: ([Word(text=w, start=i * len(x) / 16000 / 14, end=(i + 0.9) * len(x) / 16000 / 14) for i, w in enumerate(script.split())], "en"))
    script = "Kevin opened the door. Nobody was there. Then the lights went out!"
    _, c, sp = make(script=script, changes={"voice_provider": "openai", "voice": "coral"})
    assert sp.generated and sp.script == script and len(fakes.voice_requests) == 1
    done(story_service.edit_story(O, "telegram", "42", changes={"caption_y": 70})[0])
    assert len(fakes.voice_requests) == 1  # speech is paid for once
    done(story_service.edit_story(O, "telegram", "42", changes={"voice": "onyx"})[0])
    assert len(fakes.voice_requests) == 2 and fakes.voice_requests[1][2]["voice"] == "onyx"


def test_short_footage_is_stretched_without_obvious_repeats(gameplay, story_voice):
    get_settings().qc_enabled = False
    j, c, sp = make(videos=[gameplay[0].id], changes={"shot_seconds": 0.8})  # about 20 usable seconds
    assert abs(probe(Path(c.path)).duration - sp.frames / 30) < 0.15
    for a, b in zip(sp.shots, sp.shots[1:]):
        assert abs(a.src - b.src) > 0.3
    assert not any(20 <= s.src < 25 for s in sp.shots)  # the pause menu and the black part


def test_bad_shots_are_found_and_replaced(gameplay, story_voice, fakes, monkeypatch):
    """A black stretch the analysis missed is caught in the source, and a shot the reviewer rejects is replaced."""
    real = story_quality.dull_shots
    monkeypatch.setattr("tools.footage.UNUSABLE", ())
    monkeypatch.setattr("agent.story.UNUSABLE", ())
    seen = []
    monkeypatch.setattr(story_quality, "dull_shots", lambda *a: seen.append(real(*a)) or seen[-1])
    fakes.story_reviews = [dict(footage_fit=4, replace=[3], problem="shot 3 shows a menu")]
    _, c, sp = make(changes={"shot_seconds": 0.8})
    assert c.renders == 2 and c.quality["technical"]["issues"] == [] and len(sp.banned) >= 1
    assert seen[-1] == []


def test_checks_catch_real_faults(gameplay, story_voice, tmp_path):
    """Damage a good video in known ways; every fault must be reported."""
    get_settings().qc_enabled = False
    _, c, sp = make()
    wav = tmp_path / "n.wav"
    narration.tighten(Path(story_voice.path), wav, sp.style.max_pause)
    sources = {v.id: story_render.Source(Path(v.path), probe(Path(v.path))) for v in gameplay}
    files = story_render.render_shots(sp.shots, sources, sp.style, tmp_path / "shots")
    from tools.ffmpeg import run

    def codes(path, spec=sp):
        return {i.code for i in story_quality.check(path, spec, files, wav, tmp_path).issues}

    assert codes(Path(c.path)) == set()
    bad = tmp_path / "bad.mp4"
    run(["-y", "-i", c.path, "-vf", "drawbox=c=black:t=fill:enable='between(t,3,4)'", "-af", "adelay=250:all=1", "-t", str(c.end), "-preset", "ultrafast", str(bad)])
    assert {"black_frames", "audio_shift"} <= codes(bad)
    run(["-y", "-i", c.path, "-af", "volume=-14dB", "-c:v", "copy", str(bad)])
    assert "loudness" in codes(bad)
    late = sp.model_copy(update={"words": story_quality.moved(sp.words, 0.25)})
    assert "caption_sync" in codes(Path(c.path), late)
    plain = tmp_path / "plain.mp4"
    story_render.assemble(sp.shots, files, sp.words, wav, sp.frames, sp.style.model_copy(update={"captions": False}), tmp_path / "w", plain)
    assert "captions_missing" in codes(plain)


def test_claude_unavailable_still_gives_a_video(gameplay, story_voice, fakes, monkeypatch):
    from agent.llm import LLM, LLMError

    def no(*a, **k):
        raise LLMError("the daily budget is used up")
    monkeypatch.setattr(LLM, "structured", no)
    _, c, sp = make()
    assert c.quality["review"] is None and "budget is used up" in outbox()[-1] and sp.title.startswith("So Kevin")


def test_interrupted_story_continues(gameplay, story_voice, fakes, monkeypatch):
    real, calls = story_render.assemble, []

    def die(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the machine went away")
        return real(*a, **k)
    monkeypatch.setattr(story_render, "assemble", die)
    j, _ = story_service.create_story(O, "telegram", "42", changes={"shot_seconds": 1.2})
    pipeline.run(j.id)
    j = get_job(O, j.id)
    assert j.status not in ("completed", "failed") and "spec" in j.state
    asked = len(fakes.claude_requests)
    _, c, _ = done(j)
    assert [r["output_config"]["format"]["schema"]["title"] for r in fakes.claude_requests[asked:]] == ["StoryReview"]


def test_cancel_stops_quickly(gameplay, story_voice):
    from agent import service

    j, _ = story_service.create_story(O, "telegram", "42")
    t = threading.Thread(target=pipeline.run, args=(j.id,))
    t.start()
    time.sleep(4)
    service.cancel_job(O, j.id)
    t.join(20)
    assert not t.is_alive() and get_job(O, j.id).status == "cancelled"


def test_tools_and_ownership(gameplay, story_voice, fakes):
    get_settings().qc_enabled = False
    ctx = Context(O, "telegram", "42", "make a story, big captions")
    r = call(ctx, "create_story", {"settings": {"caption_size": 140, "shot_seconds": 1.2}})
    assert "job" in str(r)
    from database.models import Job
    with session_scope() as s:
        j = s.scalar(select(Job).where(Job.kind == "story"))
    assert j.plan["story"]["style"]["caption_size"] == 140
    from database.models import Approval
    from tools.registry import decide
    call(ctx, "delete_original_video", {"video_id": gameplay[1].id})
    with session_scope() as s:
        ask = s.scalar(select(Approval.id))
    assert "still using" in decide(O, ask, True) and Path(gameplay[1].path).exists()  # even when approved
    _, c, _ = done(j)
    assert "shows" in str(call(ctx, "story_details", {})) and c.id in str(call(ctx, "list_stories", {}))
    assert "edit_story" in str(call(ctx, "edit_clip", {"clip_id": c.id}))
    stranger = Context("telegram:7", "telegram", "7", "")
    assert c.id not in str(call(stranger, "list_stories", {}))
    for tool, args in (("story_details", {"story": c.id}), ("edit_story", {"story": c.id}), ("create_story", {"videos": [gameplay[0].id], "script": "one two three four five"})):
        assert execute(stranger, tool, args)[1] is False
