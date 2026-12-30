"""Whole autonomous jobs, in-process. The narrator, Whisper, ffmpeg and PostgreSQL are real; Claude and the picture services are local stand-ins."""
import json
import shutil
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import select, update

from agent import autopilot, story_service
from agent.service import get_job
from config.settings import get_settings
from database.models import ApiUsage, Notification, StoryIdea, Video
from database.session import session_scope
from tools import visuals, voice
from tools.ffmpeg import probe
from tools.story_specs import StorySpec
from workers import pipeline

O = "telegram:42"
pytestmark = pytest.mark.skipif(not (get_settings().models_dir / voice.LOCAL_DIR).exists(), reason="models not downloaded")


def run(j, status="completed"):
    pipeline.run(j.id)
    j = get_job(O, j.id)
    assert j.status == status, j.error
    return j


def spec(j):
    return StorySpec.model_validate(j.clips[0].spec["story"])


def last_message():
    with session_scope() as s:
        return s.scalar(select(Notification.body).where(Notification.clip_id.is_(None)).order_by(Notification.id.desc()))


@pytest.fixture
def media(game_files, monkeypatch):
    """Downloads from the picture services: every address is a different few seconds of video."""
    from tools.ffmpeg import run as ff

    got = []

    def fetch(url, name, cancelled=None):
        out = get_settings().footage / name
        k = len(got)
        ff(["-v", "error", "-ss", str(1 + (k * 2.3) % 13), "-t", "6", "-i", str(game_files[k % 2]), "-vf", f"hue=h={k * 40},crop=404:720,scale=720:1280", "-an", "-preset", "ultrafast", str(out)])
        got.append(url)
        return out
    monkeypatch.setattr(visuals, "fetch", fetch)
    monkeypatch.setattr(visuals, "POLL", 0.05)
    return got


def test_from_one_sentence_to_a_finished_video(gameplay, fakes):
    get_settings().kling_api_key, get_settings().visual_budget_usd = SecretStr("kling-key-123456"), 5  # ready, but not needed
    get_settings().qc_retranscribe = True
    j = run(autopilot.create(O, "telegram", "42", genre="roblox", topic="a Christmas story", seconds=15)[0])
    c, sp = j.clips[0], spec(j)
    info = probe(Path(c.path))
    assert (info.width, info.height, round(info.fps)) == (1080, 1920, 30) and abs(info.duration - 15) < 2.3
    assert 11 < info.size_bytes * 8 / info.duration / 1e6 < 20.5
    card = c.quality["scorecard"]
    assert card["passed"] and set(card["marks"]) >= {"story", "hook", "narration", "audio_mix", "overall"}, c.quality
    assert sp.style.music == "mood:mysterious" and sp.cues and sp.tale.origins == {"library": 2} and sp.style.caption_words == 1
    assert not fakes.kling_orders  # enough free footage: nothing is bought
    said = " ".join(w.text for w in sp.words)
    assert said == " ".join(x.text for x in sp.tale.sentences)
    text = last_message()
    assert "Quality check passed" in text and "invented story" in text and "#gaming" in text and "2 videos from your library" in text
    with session_scope() as s:
        assert s.scalar(select(StoryIdea.title)) == sp.title
        assert all(v.card["game"] == "Roblox" for v in s.scalars(select(Video)))  # the library learned what it has

    # one sentence again: the others are not recorded again, and the pictures stay
    lines = get_settings().voices / "lines"
    before = {p.name for p in lines.iterdir()}
    e = run(story_service.edit_story(O, "telegram", "42", respeak=[2], changes={"music_volume": 0})[0])
    new = spec(e)
    assert 1 <= len({p.name for p in lines.iterdir()} - before) <= 2 and new.tale.sentences[1].take == 2 and new.videos == sp.videos and new.title == sp.title
    assert e.clips[0].quality["technical"]["sound"]["music"] is None and new.script == sp.script
    # a livelier narrator: everything is recorded again, still the same story
    v = run(story_service.edit_story(O, "telegram", "42", changes={"voice": "bella", "voice_energy": "energetic"})[0])
    assert spec(v).script == sp.script and spec(v).narration != new.narration


def test_generated_clips_are_ordered_once_even_after_a_crash(fakes, media, monkeypatch):
    s = get_settings()
    s.qc_enabled = False
    s.fal_key, s.video_model, s.video_usd_per_second, s.visual_budget_usd = SecretStr("fal-key-1234567"), "test/video", 0.05, 1.2
    real, calls = visuals.collect, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("power cut")
        return real(*a, **k)
    monkeypatch.setattr(visuals, "collect", flaky)
    j = autopilot.create(O, "telegram", "42", genre="minecraft", seconds=24)[0]
    pipeline.run(j.id)
    assert get_job(O, j.id).status == "queued"
    j = run(j)
    sp = spec(j)
    assert len(fakes.video_requests) == 3 and fakes.written == 1 and sp.tale.origins == {"generated": 3}
    prompts = [b["prompt"] for _, b in fakes.video_requests]
    assert all("voxel" in p and "no logos" in p for p in prompts) and "sentence 1" in prompts[0]
    with session_scope() as db:
        assert db.scalars(select(ApiUsage.cost_usd).where(ApiUsage.purpose == "visuals")).all() == [pytest.approx(0.3)] * 3
        vids = {v.id: v for v in db.scalars(select(Video))}
    assert all(v.source == "generated:test/video" and v.license["prompt"] for v in vids.values())
    third = sp.shots[len(sp.shots) // 6]
    assert "sentence 1" in vids[third.video].license["prompt"]  # the opening shows the clip made for the opening


def test_kling_makes_a_shot_for_every_sentence(game_files, fakes, monkeypatch):
    from tools.ffmpeg import run as ff

    def fetch(url, name, cancelled=None):
        out = get_settings().footage / name
        ff(["-v", "error", "-stream_loop", "-1", "-i", str(game_files[int(url[-5]) % 2]), "-t", "15", "-vf", "crop=404:720,scale=720:1280", "-an", "-preset", "ultrafast", str(out)])
        return out
    monkeypatch.setattr(visuals, "fetch", fetch)
    s = get_settings()
    s.qc_enabled = False
    s.kling_api_key, s.visual_budget_usd = SecretStr("kling-key-123456"), 5
    real, calls = visuals.collect, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("power cut")
        return real(*a, **k)
    monkeypatch.setattr(visuals, "collect", flaky)
    j = autopilot.create(O, "telegram", "42", genre="roblox", seconds=24)[0]
    pipeline.run(j.id)
    j = run(j)
    sp = spec(j)
    clips = j.state["clips"]
    assert len(fakes.kling_orders) == len(clips) >= 2 and sum(len(c["spots"]) for c in clips) == len(sp.tale.sentences)
    with session_scope() as db:
        assert sum(db.scalars(select(ApiUsage.cost_usd).where(ApiUsage.purpose == "visuals"))) == pytest.approx(sum(c["cost"] for c in clips))
    # what is on screen while a sentence is spoken comes from the shot made for it
    from tools import timeline
    when = timeline.spans(sp.tale.sentences, sp.words, sp.frames / sp.style.fps)
    good, table = 0, []
    for sh in sp.shots:
        t = (sh.f0 + sh.f1) / 2 / sp.style.fps
        k = next(i for i, (a, b) in enumerate(when) if t < b)
        video, a, b = sp.tale.spots[k]
        table.append((round(sh.f0 / 30, 1), round(sh.f1 / 30, 1), "says", k, [round(x, 1) for x in when[k]], "needs", video[:3], a, b, "got", sh.video[:3], sh.src))
        good += sh.video == video and sh.src < b + 0.5 and sh.src + (sh.f1 - sh.f0) / sp.style.fps > a - 0.5
    assert good == len(sp.shots), "\n".join(map(str, table))
    assert not any(p.video == q.video and p.punch == q.punch and abs(p.src + (p.f1 - p.f0) / 30 - q.src) < 0.25 for p, q in zip(sp.shots, sp.shots[1:]))  # every cut can be seen
    e = spec(run(story_service.edit_story(O, "telegram", "42", changes={"shot_seconds": 0.8})[0]))  # faster cuts keep the pictures with their sentences
    assert len(e.shots) > len(sp.shots) and len(fakes.kling_orders) == len(clips)
    for sh in e.shots:
        k = next(i for i, (a, b) in enumerate(when) if (sh.f0 + sh.f1) / 60 < b)
        assert sh.video == e.tale.spots[k][0]


def test_stock_is_credited_and_used_where_it_belongs(fakes, media):
    s = get_settings()
    s.qc_enabled = False
    s.pexels_api_key = SecretStr("pexels-key-1234")
    j = run(autopilot.create(O, "telegram", "42", genre="scary", seconds=14)[0])
    sp = spec(j)
    assert sp.tale.origins["stock"] >= 3 and "Artist 1" in last_message() and "Pexels" in last_message() and not any("tiny" in u for u in media)
    assert fakes.stock_queries[0][1]["Authorization"] == "pexels-key-1234" and sp.style.voice == "george"
    with session_scope() as db:
        assert all(v.license["page"].startswith("https://www.pexels.com") for v in db.scalars(select(Video)))
    assert not story_service.waiting_footage(O)  # downloads never count as footage the user sent


def test_wrong_game_in_the_library_is_not_used(gameplay, fakes):
    """The files look usable until they are looked at: then the job says so instead of showing the wrong game."""
    get_settings().qc_enabled = False
    fakes.game = "Racing Simulator"
    j = run(autopilot.create(O, "telegram", "42", genre="minecraft", seconds=14)[0], "failed")
    assert "no Minecraft gameplay" in j.error and "The story is kept" in j.error and not j.clips


def test_poor_results_are_corrected_and_never_called_passed(gameplay, fakes):
    fakes.story_reviews = [dict(readability=5, caption_height=30, footage_fit=5, replace=[2])] + [dict(footage_fit=5, problem="the footage is generic")] * 5
    with session_scope() as s:
        s.execute(update(Video).values(card={"game": "Roblox", "gameplay": True, "look": "x"}))
    j = run(autopilot.create(O, "telegram", "42", genre="roblox", seconds=14)[0])
    c = j.clips[0]
    assert c.renders == 2 and spec(j).style.caption_y == 30 and c.quality["scorecard"]["below"] == ["relevance", "overall"]
    assert "NOT passed: below 8/10 in footage fit, overall" in last_message() and "Quality check passed" not in last_message()


def test_library_folder_and_chat_size_copy(game_files, fakes, monkeypatch):
    s = get_settings()
    s.qc_enabled = False
    folder = s.library / "roblox"
    folder.mkdir(parents=True, exist_ok=True)
    for f in game_files:
        shutil.copy(f, folder / f.name)
    s.telegram_max_upload_mb = 12
    try:
        assert "roblox/run1.mp4" in json.dumps(story_service.library(O))
        j = run(autopilot.create(O, "telegram", "42", genre="roblox", seconds=14)[0])
    finally:
        shutil.rmtree(folder)
    c = Path(j.clips[0].path)
    small = c.with_suffix(".small.mp4")
    assert c.stat().st_size > 12e6 > small.stat().st_size > 2e6 and abs(probe(small).duration - probe(c).duration) < 0.1 and probe(small).width == 1080
