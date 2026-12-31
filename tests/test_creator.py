"""Autonomous videos: writing, picture sources, scoring, scheduling. No rendering."""
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import numpy as np
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from agent import autopilot, creator, memory
from agent.llm import LLM, BudgetExceeded, check_daily_budget, record_cost, spent_on_job, spent_today
from agent.service import UserError
from bots import core
from config.settings import get_settings
from database.models import Job, Notification
from database.session import session_scope
from tools import sound, story_quality, timeline, visuals, voice
from tools.ffmpeg import MediaError
from tools.narration import RATE, read_wav, write_wav
from tools.specs import Word
from tools.story_specs import EFFECTS, MOODS, Brief, Cue, Sentence, Shot, Tale

O = "telegram:42"


def write(**kw):
    return creator.write(LLM(O, "job1"), Brief(**({"genre": "roblox", "seconds": 20} | kw)), 3.0)


def tale(**kw):
    return Tale(**(dict(title="T", description="D", hashtags=["a"], genre="custom", fictional=True, premise="p", mood="tense", sentences=[Sentence(text="One two three.")]) | kw))


def jobs():
    with session_scope() as s:
        return list(s.scalars(select(Job).order_by(Job.created_at)))


# ---------------------------------------------------------------- writing

def test_script_has_the_right_length_and_direction(fakes):
    t = write(topic="Christmas")
    n = sum(len(x.text.split()) for x in t.sentences)
    assert abs(n - 60) <= 5 and t.fictional and t.scores["hook"] == 9 and "Christmas" in str(fakes.claude_requests[0])
    assert [x.sound for x in t.sentences][:5] == ["whoosh", None, None, None, "impact"]  # two effects in a row were thinned out
    assert "Fictional story." in creator.caption(t) and "#story" in creator.caption(t)


def test_weak_or_wrong_scripts_are_rewritten(fakes):
    fakes.drafts = [{"sentences": [dict(text="Too short.", show="", search="", beat="setup", delivery="neutral", speaker="narrator", sound=None)] * 3}]
    fakes.verdicts = [dict(story=5, hook=4, advice="Start with the dragon.")]
    t = write()
    asked = [r["messages"][0]["content"] for r in fakes.claude_requests if r["output_config"]["format"]["schema"]["title"] == "Draft"]
    assert len(asked) == 3 and "It has 6 words" in asked[1] and "Start with the dragon" in asked[2] and t.scores["story"] == 8


def test_attempts_are_limited_and_the_best_version_is_kept_with_its_real_marks(fakes):
    fakes.verdicts = [dict(story=6, hook=6), dict(story=7, hook=7), dict(story=5, hook=5), dict(story=4, hook=4), dict(story=9, hook=9)]
    t = write()
    assert t.scores["story"] == 7 and fakes.written == 4


def test_earlier_stories_are_not_told_again(fakes):
    old = write()
    creator.remember(O, "old", old)
    fakes.drafts = [dict(title="Another name", premise=old.premise, sentences=[x.model_dump(exclude={"take"}) for x in old.sentences])]
    new = write()
    prompts = str(fakes.claude_requests)
    assert old.premise[:40] in prompts and "too close to the earlier story" in prompts and creator.likeness(new.premise, old.premise) < 0.6


def test_facts_must_be_certain(fakes):
    fakes.verdicts = [dict(doubtful=["Goldfish forget everything after three seconds"])]
    t = write(genre="facts")
    assert not t.fictional and "Goldfish" in str(fakes.claude_requests[-2]) and "Fictional" not in creator.caption(t)
    fakes.verdicts = [dict(doubtful=["x"])] * 9
    with pytest.raises(MediaError, match="sure about"):
        write(genre="facts")
    fakes.verdicts = [dict(unsafe="about a real private person")] * 9
    with pytest.raises(MediaError, match="fit to publish"):
        write()


# ---------------------------------------------------------------- sound

def test_original_music_and_effects_are_clean():
    for m in MOODS:
        x = sound.compose(m)
        assert 12 < len(x) / RATE < 40 and np.abs(x).max() <= 0.81 and abs(x[0] - x[-1]) < 0.05 and np.sqrt((x**2).mean()) > 0.05
    for e in EFFECTS:
        x, at = sound.effect(e)
        assert np.isfinite(x).all() and np.abs(x).max() <= 0.96 and 0 <= at <= len(x) / RATE


def test_mix_meets_the_targets_and_keeps_the_voice_in_front(voiceover, tmp_path):
    from tools.render import measure_loudness

    x, _ = read_wav(voiceover[0])
    sec = len(x) / RATE
    st = sound.mix(voiceover[0], sec, tmp_path / "a.wav", tmp_path, music="mood:epic", music_volume=1.0, cues=[Cue(t=0.01, sound="riser"), Cue(t=5, sound="impact"), Cue(t=sec - 0.1, sound="sting")])
    m = measure_loudness(tmp_path / "a.wav")
    assert abs(float(m["input_i"]) + 14) < 1 and float(m["input_tp"]) <= -1 and st["music_below_voice_db"] == 12 and st["effects"] == 3
    assert abs(len(read_wav(tmp_path / "a.wav")[0]) / RATE - sec) < 0.02
    noisy = tmp_path / "n.wav"
    write_wav(noisy, (x * 0.5 + np.random.default_rng(1).normal(0, 0.005, len(x))).astype(np.float32), RATE)
    assert sound.mix(noisy, sec, tmp_path / "b.wav", tmp_path, clean=True)["denoised"] and not sound.mix(voiceover[0], sec, tmp_path / "c.wav", tmp_path, clean=True)["denoised"]
    with pytest.raises(ValueError, match="no mood"):
        sound.music_file("mood:angry")


# ---------------------------------------------------------------- direction

def test_direction_follows_the_story():
    lines = [Sentence(text="It was a calm day.", beat="calm"), Sentence(text="Then he heard a noise there.", beat="build"), Sentence(text="It was HIM all along.", beat="twist", sound="sting")]
    words = [Word(text=w, start=i * 0.8, end=i * 0.8 + 0.7) for i, w in enumerate(" ".join(x.text for x in lines).split())]
    when = timeline.spans(lines, words, 13.0)
    assert [round(a, 1) for a, _ in when] == [0.0, 4.0, 8.8] and timeline.cues(lines, when) == [Cue(t=8.8, sound="sting")]
    pace = [(a, b, timeline.PACE[x.beat]) for x, (a, b) in zip(lines, when)]
    cuts = timeline.plan_cuts(words, 390, 30, 1.2, pace)
    calm = [b - a for a, b in zip(cuts, cuts[1:]) if b <= 122]
    fast = [b - a for a, b in zip(cuts, cuts[1:]) if a >= 262]
    assert np.mean(calm) > 1.4 * np.mean(fast)
    shots = timeline.direct([Shot(f0=a, f1=b, video="v", src=0) for a, b in zip(cuts, cuts[1:])], 30, lines, when)
    assert shots[0].move == "out" and [s.enter for s in shots].count("snap") + [s.enter for s in shots].count("flash") == 1


def test_generated_shots_play_in_order_unless_faulty():
    when, spots = [(0, 3), (3, 6)], {0: ("a", 0, 3), 1: ("a", 3, 5)}
    cuts = [0, 30, 60, 90, 120, 150, 180]
    got = timeline.follow(cuts, 30, when, spots, [], ["x", "y"])
    assert [got[i].src for i in range(3)] == [0, 1, 2] and all(3 <= got[i].src <= 4 for i in range(3, 6)) and got[4].what == "y" and got[0].punch != got[1].punch
    assert set(timeline.follow(cuts, 30, when, spots, [("a", 1.2, 1.8)], ["x", "y"])) == {0, 2, 3, 4, 5}


def test_footage_from_the_last_video_is_avoided():
    from tests.test_story import library, shoot, talk

    ms, dur = library()
    shots, _ = shoot(talk(60), ms, dur, seen=[("v0", 0.0, 60.0)])
    assert sum(s.video == "v1" for s in shots) > 0.85 * len(shots)


# ---------------------------------------------------------------- voice

def test_delivery_reaches_each_provider(fakes, tmp_path):
    s = get_settings()
    s.elevenlabs_api_key = s.openai_api_key = SecretStr("voice-key-123456")
    voice.synthesize("It was behind him.", tmp_path / "a.wav", "elevenlabs", "JBFqnCBsd6RMkjVDRZzb", 1, delivery="whisper", energy="energetic", take=1, before="He stopped.", after="It breathed.")
    body = fakes.voice_requests[0][2]
    assert body["voice_settings"]["stability"] < 0.3 and body["previous_text"] == "He stopped." and body["next_text"] == "It breathed." and body["seed"]
    voice.synthesize("It was behind him.", tmp_path / "b.wav", "openai", "onyx", 1, delivery="tense")
    assert "hushed" in fakes.voice_requests[1][2]["instructions"]
    keys = {voice.cache_key("x", "openai", "onyx", 1, d, e, t) for d in ("neutral", "tense") for e in ("normal", "calm") for t in (0, 1)}
    assert len(keys) == 8


# ---------------------------------------------------------------- pictures

def test_sources_say_what_is_missing():
    s = get_settings()
    assert set(visuals.problems()) == {"generated", "stock"}
    s.fal_key, s.video_model, s.video_usd_per_second = SecretStr("fal-key-1234567"), "test/video", 0.05
    assert "VISUAL_BUDGET_USD" in visuals.problems()["generated"]  # a key alone never spends money
    s.visual_budget_usd = 1.0
    assert "generated" not in visuals.problems() and visuals.affordable(45) == 3 and visuals.affordable(10) == 2


def test_the_key_is_only_sent_to_the_provider(fakes):
    s = get_settings()
    s.fal_key, s.video_model, s.video_usd_per_second = SecretStr("fal-key-1234567"), "test/video", 0.05
    o = visuals.submit("a snowy castle")
    head, body = fakes.video_requests[0]
    assert head["Authorization"] == "Key fal-key-1234567" and body["aspect_ratio"] == "9:16" and visuals.collect(o).startswith("https://media")
    with pytest.raises(visuals.VisualError, match="unexpected address"):
        visuals.collect(o | {"status": "https://evil.example.com/x"})
    fakes.video_errors = {0: "content policy"}
    with pytest.raises(visuals.VisualError, match="content policy"):
        visuals.collect(o)


def kling(budget=6.0, **kw):
    s = get_settings()
    s.kling_resolution = "1080p"
    s.kling_api_key, s.visual_budget_usd = SecretStr("kling-key-123456"), budget
    for k, v in kw.items():
        setattr(s, k, v)


def test_kling_gets_one_shot_per_sentence_within_the_budget():
    lines = [("a boy in a red hat; running", "build", 2.6)] * 9 + [("a dark door opens", "twist", 4.1)] * 3
    kling()
    clips = visuals.storyboard(lines, "snowy night " * 30)
    assert [k for c in clips for k, *_ in c["spots"]] == list(range(12)) and all(3 <= c["seconds"] <= 15 and len(c["spots"]) <= 6 for c in clips)
    assert sum(c["cost"] for c in clips) <= 6 and all(b - a >= sec - 0.3 for c in clips for (k, a, b), sec in zip(c["spots"], [lines[k][2] for k, *_ in c["spots"]]))
    for c in clips:
        shots = re.findall(r"shot (\d), (\d+), ([^;]+);", c["prompt"])
        assert [int(n) for n, _, _ in shots] == list(range(1, len(c["spots"]) + 1)) and sum(int(m) for _, m, _ in shots) == c["seconds"]
        assert len(c["prompt"]) <= 2560 and all(len(w) <= 512 and "No text" in w for _, _, w in shots)
    kling(2.0)
    assert sum(c["cost"] for c in visuals.storyboard(lines, "x")) <= 2.0
    kling(1.0)
    with pytest.raises(visuals.VisualError, match="too small"):
        visuals.storyboard(lines, "x")
    assert "generated" not in visuals.problems()
    kling(0)
    assert "Kling costs $0.112 per second" in visuals.problems()["generated"]
    kling(6, kling_model="kling-4.0-flash")
    assert "has no 1080p" in visuals.problems()["generated"]


def test_kling_orders_wait_recover_and_explain(fakes, monkeypatch):
    monkeypatch.setattr(visuals, "POLL", 0.01)
    kling()
    fakes.kling_refusals = [(429, 1303)]  # too many at once: waits
    o = visuals.submit("shot 1, 5, x;", 5, "job1-0")
    assert visuals.submit("shot 1, 5, x;", 5, "job1-0") == o and len(fakes.kling_orders) == 1  # found again, not paid again
    sent = fakes.kling_orders[0]
    assert sent["auth"] == "Bearer kling-key-123456" and sent["model"] == "kling-3.0"
    assert sent["settings"] == {"resolution": "1080p", "aspect_ratio": "9:16", "duration": 5, "audio": "off", "multi_shot": True}
    assert visuals.collect(o) == "https://media.example.com/k0.mp4"
    fakes.kling_failed = {"k0"}
    with pytest.raises(visuals.VisualError, match="content risk"):
        visuals.collect(o)
    for status, code, text in ((429, 1102, "used up"), (401, 1002, "rejected"), (400, 1301, "content policy")):
        fakes.kling_refusals = [(status, code)]
        with pytest.raises(visuals.VisualError, match=text):
            visuals.submit("x", 5, "job1-9")


def test_the_default_setup_spends_nothing_but_a_little_claude(fakes):
    s = get_settings()
    assert s.visual_sources[-1] == "generated" and s.visual_budget_usd == 0 and s.tts_provider == "local" and s.kling_resolution == "720p"
    write()
    assert {r["model"] for r in fakes.claude_requests} == {"claude-haiku-5-5"} and "fallbacks" not in fakes.claude_requests[0]
    s.claude_writer_model = "claude-sonnet-5-6"
    write()
    assert fakes.claude_requests[-1]["model"] == "claude-sonnet-5-6" and fakes.claude_requests[-1]["fallbacks"] == "default"


def test_library_matching():
    assert visuals.fits({"game": "Minecraft", "gameplay": True}, "x.mp4", "minecraft") == 1
    assert visuals.fits({"game": "Fortnite", "gameplay": True}, "x.mp4", "minecraft") == 0
    assert visuals.fits({"gameplay": False}, "podcast.mp4", None) == 0
    assert visuals.fits({"folder": "roblox"}, "a.mp4", "roblox") == 1 and visuals.fits(None, "roblox run.mp4", "roblox") == 1
    assert visuals.game_of("custom", "a Fortnite legend") == "fortnite" and visuals.game_of("scary", "an old house") is None


def test_no_pictures_means_a_clear_refusal_and_no_job(fakes):
    with pytest.raises(UserError, match="your library has no Roblox gameplay"):
        autopilot.create(O, "telegram", "42", genre="roblox")
    get_settings().pexels_api_key = SecretStr("pexels-key-1234")
    with pytest.raises(UserError, match="stock libraries have no Minecraft gameplay"):
        autopilot.create(O, "telegram", "42", genre="minecraft")
    assert not jobs() and not fakes.claude_requests
    assert autopilot.create(O, "telegram", "42", genre="scary")  # licensed stock suits this one


# ---------------------------------------------------------------- money

def test_paid_services_count_against_the_daily_budget():
    record_cost(O, "j", "visuals", "test/video", 6.0)
    assert spent_today() == 6 and spent_on_job("j") == 0
    check_daily_budget(3.9)
    with pytest.raises(BudgetExceeded):
        check_daily_budget(4.1)


# ---------------------------------------------------------------- marks

def good_report(**kw):
    return story_quality.StoryReport(**(dict(audio_offset=0, caption_error=0.03, captions_visible=1, caption_wer=0.05, loudness_lufs=-14, true_peak_db=-1.5, words_per_second=3,
                                             pitch_variation=3, sound={"music_below_voice_db": 16}) | kw))


def test_nothing_passes_without_every_mark():
    op = NS(readability=9, footage_fit=8, visual_quality=8, editing=8)
    t = tale(scores={"story": 8, "hook": 9})
    card = story_quality.scorecard(good_report(), op, t, 8)
    assert card["passed"] and len(card["marks"]) == 10
    blind = story_quality.scorecard(good_report(), None, t, 8)
    assert not blind["passed"] and set(blind["unrated"]) == {"caption_look", "relevance", "visuals", "editing"}
    for kw, cat in ((dict(true_peak_db=-0.2, loudness_lufs=-16), "audio_mix"), (dict(caption_error=0.2), "caption_sync"), (dict(pitch_variation=0.8), "narration"), (dict(mumbled=[1, 2]), "narration"),
                    (dict(sound={"music_below_voice_db": 6}), "audio_mix")):
        assert cat in story_quality.scorecard(good_report(**kw), op, t, 8)["below"], kw
    assert "relevance" in story_quality.scorecard(good_report(), NS(readability=9, footage_fit=6, visual_quality=8, editing=8), t, 8)["below"]


def test_flat_voices_are_recognised():
    t = np.arange(16000 * 4) / 16000
    flat = np.sign(np.sin(2 * np.pi * 120 * t)) * 0.3
    lively = np.sign(np.sin(2 * np.pi * np.cumsum(120 * 2 ** (np.sin(2 * np.pi * 0.7 * t) * 5 / 12)) / 16000)) * 0.3
    assert story_quality.pitch_variation(flat) < 0.5 and 2.5 < story_quality.pitch_variation(lively) < 5


# ---------------------------------------------------------------- schedule and commands

def test_schedule_starts_each_slot_once(gameplay):
    x = autopilot.schedule(O, "telegram", "42", per_day=2, genres=["roblox", "funny"], seconds=30, first_hour=9, last_hour=19, timezone="Europe/Zurich")
    with session_scope() as s:
        s.merge(x).last_slot = datetime(2026, 7, 1, tzinfo=UTC)
    get_settings().max_active_jobs_per_user = 20
    day = datetime(2026, 7, 2, tzinfo=UTC)
    from sqlalchemy import update as up

    from database.models import Video
    with session_scope() as s:
        s.execute(up(Video).values(card={"game": "Roblox", "gameplay": True}))
    assert [t.hour for t in autopilot.slots(x, day)] == [7, 17]  # 9:00 and 19:00 in Zurich in summer
    assert not autopilot.tick(day + timedelta(hours=6))
    assert len(autopilot.tick(day + timedelta(hours=7, minutes=1))) == 1 and not autopilot.tick(day + timedelta(hours=7, minutes=2))
    assert len(autopilot.tick(day + timedelta(hours=17, minutes=5))) == 1
    assert [j.plan["story"]["brief"]["genre"] for j in jobs()] == ["roblox", "funny"]
    assert not autopilot.tick(day + timedelta(days=1, hours=15))  # eight hours late: skipped
    assert not autopilot.tick(day + timedelta(days=1, hours=16))
    autopilot.pause(O)
    assert not autopilot.tick(day + timedelta(days=1, hours=17, minutes=1)) and "paused" in autopilot.describe(autopilot.current(O))


def test_a_scheduled_video_that_cannot_start_says_so():
    autopilot.schedule(O, "telegram", "42", per_day=1, genres=["roblox"])
    now = datetime.now(UTC).replace(hour=9, minute=1) + timedelta(days=1)
    assert not autopilot.tick(now) and not autopilot.tick(now)
    with session_scope() as s:
        notes = [n.body for n in s.scalars(select(Notification))]
    assert len(notes) == 1 and "no Roblox gameplay" in notes[0]
    with pytest.raises(UserError, match="time zone"):
        autopilot.schedule(O, "telegram", "42", per_day=1, genres=["roblox"], timezone="Mars/Base")


def test_commands_without_the_chat_model(gameplay):
    text = core.command(O, "create", "scary 30s x2 an old elevator", "telegram", "42")
    assert "2 scary videos" in text and "about an old elevator" in text
    a, b = jobs()
    assert a.plan["story"]["brief"]["seconds"] == 30 and a.id != b.id and a.plan["story"]["style"]["caption_words"] == 1
    assert "30 s scary video: an old elevator" in core.status_text(a)
    assert "3 videos a day" in core.command(O, "schedule", "3 roblox,scary 40 Europe/Zurich", "telegram", "42") and autopilot.current(O).genres == ["roblox", "scary"]
    assert "paused" in core.command(O, "schedule", "off", "telegram", "42")
    with pytest.raises(UserError, match="limit"):
        autopilot.create(O, "telegram", "42", genre="scary", count=5)


def test_saved_preferences_beat_the_built_in_look(gameplay):
    memory.remember(O, "preference", "story.caption_words", "2")
    st = autopilot.style_for(O, "scary", {"shot_seconds": 0.8})
    assert (st.caption_words, st.shot_seconds, st.voice_speed) == (2, 0.8, 1.0)


def test_characters_speak_with_their_own_voice():
    for who in voice.CHARACTERS:
        for narrator in voice.LOCAL_VOICES:
            name, pitch = voice.character("local", narrator, who)
            assert name in voice.LOCAL_VOICES and name != narrator and 0.75 < pitch < 1.4
    assert voice.character("local", "adam", "narrator") == ("adam", 1.0) and voice.character("elevenlabs", "abcdefgh1234", "girl") == ("abcdefgh1234", 1.0)
    assert voice.cache_key("Hi.", "local", "bella", 1) != voice.cache_key("Hi.", "local", "bella", 1, pitch=1.2)


def test_music_grows_towards_the_end_but_never_covers_the_voice(voiceover, tmp_path):
    sec = len(read_wav(voiceover[0])[0]) / RATE
    level = []
    for build in (False, True):
        st = sound.mix(voiceover[0], sec, tmp_path / "a.wav", tmp_path, music="mood:tense", build=build)
        bed = sound._read_float(tmp_path / "music.wav")
        assert st["music_below_voice_db"] >= 12 and len(bed)
        x = read_wav(tmp_path / "a.wav")[0]
        n = len(x) // 5
        level.append(np.sqrt((x[-n:] ** 2).mean()) / np.sqrt((x[:n] ** 2).mean()))
    assert level[1] > level[0]


def test_a_script_that_ends_quietly_is_written_again(fakes):
    fakes.verdicts = [dict(climax=4, advice="End at the peak.")]
    t = write()
    asked = [r["messages"][0]["content"] for r in fakes.claude_requests if r["output_config"]["format"]["schema"]["title"] == "Draft"]
    assert len(asked) == 2 and "climax 4/10" in asked[1] and "End at the peak" in asked[1] and t.scores["climax"] == 8


def test_a_comedy_may_open_with_its_whole_joke():
    from agent.creator import Draft, DraftSentence, _check
    line = lambda text: DraftSentence(text=text, show="x", search="x", beat="build", delivery="neutral", speaker="narrator", sound=None)  # noqa: E731
    draft = lambda first: Draft(premise="p", title="t", description="d", hashtags=[], fictional=True, mood="funny", look="x", sentences=[line(first), line("You take a number."), line("Ninety-nine.")])  # noqa: E731
    joke = "You're so tired that your bank gets robbed, and you think the robber works there."
    n = lambda d: sum(len(x.text.split()) for x in d.sentences)  # noqa: E731
    assert _check(draft(joke), n(draft(joke)), [], False) == []
    long = "In this quiet little town the bank gets robbed and people think the robber works there."
    assert any("first sentence" in p for p in _check(draft(long), n(draft(long)), [], False))
