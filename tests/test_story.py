"""Story mode building blocks: cutting, footage choice, captions, timing, settings. No jobs."""
import re

import numpy as np
import pytest

from agent import memory, story_service
from agent.service import UserError
from config.settings import get_settings
from tools import narration, story_captions, timeline, voice
from tools.ffmpeg import MediaError
from tools.specs import Word
from tools.story_specs import Moment, StoryStyle

O = "telegram:42"


def talk(n=120, gap=0.3):
    out, t = [], 0.1
    for i in range(n):
        out.append(Word(text=f"word{i}" + ("." if i % 11 == 10 else "," if i % 5 == 4 else ""), start=round(t, 3), end=round(t + gap - 0.02, 3)))
        t += gap + (0.3 if i % 11 == 10 else 0)
    return out


def library(videos=2, scenes=10, length=6.0):
    rng = np.random.default_rng(3)
    ms = []
    for v in range(videos):
        for k in range(scenes):
            look = rng.random(72).round(2).tolist()
            ms += [Moment(video=f"v{v}", t=k * length + d, a=k * length, b=(k + 1) * length, motion=0.5, look=look) for d in (1, 3, 5)]
    return ms, {f"v{v}": scenes * length for v in range(videos)}


@pytest.mark.parametrize("target", [0.7, 0.95, 2.0])
def test_cuts_fall_on_words_and_keep_the_pace(target):
    words = talk()
    frames = round((words[-1].end + 0.3) * 30)
    cuts = timeline.plan_cuts(words, frames, 30, target)
    lengths = np.diff(cuts) / 30
    lo, hi = timeline.bounds(target)
    assert cuts[0] == 0 and cuts[-1] == frames and abs(lengths.mean() - target) < target * 0.3
    assert lengths.min() >= min(lo, 0.3) and lengths.max() <= hi * 1.4
    starts = {round(w.start * 30) for w in words}
    assert sum(c in starts for c in cuts[1:-1]) >= 0.95 * (len(cuts) - 2)


def test_silence_without_words_is_still_cut():
    cuts = timeline.plan_cuts([Word(text="hi", start=0.1, end=0.3), Word(text="there", start=9, end=9.4)], 300, 30, 1.0)
    assert max(np.diff(cuts)) / 30 < 2.5


def shoot(words, ms, dur, wanted=None, **kw):
    frames = round((words[-1].end + 0.3) * 30)
    lines = timeline.phrases(words)
    return timeline.assign(timeline.plan_cuts(words, frames, 30, 0.95), 30, lines, ms, wanted or {}, dur, **kw), lines


def test_enough_footage_is_never_repeated_and_views_alternate():
    ms, dur = library()
    shots, _ = shoot(talk(), ms, dur)
    assert all(s.reuse == 0 for s in shots)
    spans = [(s.video, s.src, s.src + (s.f1 - s.f0) / 30) for s in shots]
    for i, a in enumerate(spans):
        assert not any(a[0] == b[0] and min(a[2], b[2]) - max(a[1], b[1]) > 0.16 * (a[2] - a[1]) for b in spans[:i])
    scene = [(s.video, s.src // 6) for s in shots]
    assert sum(a == b for a, b in zip(scene, scene[1:])) <= 1
    assert all(int(s.src // 6) == int((s.src + (s.f1 - s.f0) / 30) // 6) for s in shots)  # no shot runs across a cut in the footage


def test_short_footage_is_reused_far_apart_with_another_camera():
    ms, dur = library(videos=1, scenes=3, length=4)  # 12 s for 45 s of story
    shots, _ = shoot(talk(), ms, dur)
    assert any(s.reuse for s in shots) and all(s.punch > 1 for s in shots if s.reuse % 6)
    for a, b in zip(shots, shots[1:]):
        assert a.video != b.video or abs(a.src - b.src) > 0.3
    counts = np.bincount([s.reuse for s in shots])
    assert counts.max() >= 8 and len(counts) <= 8  # evenly worn, not one favourite over and over


def test_matching_moments_win_and_unusable_ones_never_appear():
    ms, dur = library()
    ms[7].kind = ms[8].kind = "menu"
    wanted = {i: [(i * 6 + 13) % len(ms)] for i in range(0, 12)}
    shots, lines = shoot(talk(), ms, dur, wanted)
    hit = sum(any(s.line == ln and s.video == ms[m[0]].video and ms[m[0]].a <= s.src < ms[m[0]].b for s in shots) for ln, m in wanted.items() if ms[m[0]].kind != "menu")
    assert hit >= 10


def test_same_input_same_edit_and_banned_footage_stays_out():
    ms, dur = library()
    a, _ = shoot(talk(), ms, dur, seed=5)
    assert a == shoot(talk(), ms, dur, seed=5)[0] and a != shoot(talk(), ms, dur, seed=6)[0]
    ban = [("v0", 0.0, 60.0)]
    assert all(s.video == "v1" for s in shoot(talk(), ms, dur, banned=ban)[0])
    kept = {i: s for i, s in enumerate(a) if i != 4}
    b, _ = shoot(talk(), ms, dur, seed=5, keep=kept, banned=[(a[4].video, a[4].src, a[4].src + 1)])
    assert [i for i, (x, y) in enumerate(zip(a, b)) if x != y] == [4]


# ---------------------------------------------------------------- captions

def test_each_word_is_shown_alone_from_its_first_frame():
    st = StoryStyle()
    words = [Word(text="Kevin", start=0.5, end=0.8), Word(text="had", start=0.8, end=1.0), Word(text="NO", start=1.0, end=1.3), Word(text="idea.", start=1.3, end=1.7),
             Word(text="Why?", start=2.9, end=3.2)]
    plan = story_captions.schedule(words, 120, st)
    assert [(a, t) for a, _, t, _ in plan] == [(15, ["kevin"]), (24, ["had"]), (30, ["NO"]), (39, ["idea"]), (87, ["why?"])]
    assert plan[0][1] == 24 and plan[3][1] < 60  # no gap inside a sentence, and nothing lingers through a long pause
    ass = story_captions.build(words, 120, st)
    assert r"\pos(540,1114)" in ass and "Nunito Black,104" in ass and r"\fscx85" in ass


def test_caption_settings():
    words = [Word(text=t, start=i * 0.4, end=i * 0.4 + 0.35) for i, t in enumerate("one {two} three supercalifragilisticexpialidocious".split())]
    ass = story_captions.build(words, 60, StoryStyle(caption_words=3, caption_highlight="#FF0000", caption_case="upper", caption_animation="none", caption_outline=0, caption_y=20))
    lines = [x for x in ass.splitlines() if x.startswith("Dialogue")]
    assert r"\pos(540,384)" in lines[0] and lines[0].endswith("ONE{\\r} TWO THREE") and "\\1c&H000000FF&}TWO" in lines[1] and "{two}" not in ass.lower()
    size = int(re.search(r"\\fs(\d+)", lines[-1])[1])
    assert story_captions.text_width("SUPERCALIFRAGILISTICEXPIALIDOCIOUS", story_captions.fonts()["Nunito Black"], size) <= 1080 * 0.91
    assert "Dialogue" not in story_captions.build(words, 60, StoryStyle(captions=False))
    with pytest.raises(ValueError, match="Available: Anton"):
        story_service.style_for(O, {"caption_font": "Papyrus"})


def test_groups_without_a_colour_build_up_word_by_word():
    words = [Word(text=t, start=i * 0.4, end=i * 0.4 + 0.35) for i, t in enumerate("one two three".split())]
    lines = [x for x in story_captions.build(words, 60, StoryStyle(caption_words=3, caption_animation="none")).splitlines() if x.startswith("Dialogue")]
    assert lines[0].count(r"\alpha&HFF&") == 2 and lines[2].count("alpha") == 0


def test_unreadably_short_words_join_the_next():
    words = [Word(text="and", start=0.0, end=0.03), Word(text="he", start=0.04, end=0.3), Word(text="ran", start=0.3, end=0.6)]
    assert [t for _, _, t, _ in story_captions.schedule(words, 30, StoryStyle())] == [["and he"], ["ran"]]


# ---------------------------------------------------------------- narration

def test_script_spelling_with_recorded_timing():
    heard = [Word(text=t, start=i * 0.5, end=i * 0.5 + 0.4) for i, t in enumerate("so kevin found 40 dollars and a one v one near us".split())]
    out, agree = narration.align_script("So Kevin found $40 — and a 1v1 near xXHussXx!", heard)
    assert [w.text for w in out] == ["So", "Kevin", "found", "$40", "and", "a", "1v1", "near", "xXHussXx!"] and agree > 0.6
    assert all(a.start < b.start and a.end <= b.start + 1e-6 for a, b in zip(out, out[1:]))
    assert out[1].start == 0.5 and out[7].start == heard[10].start


def test_pauses_are_tightened_and_the_original_is_untouched(tmp_path, voiceover):
    x, rate = narration.read_wav(voiceover[0])
    src = tmp_path / "slow.wav"
    narration.write_wav(src, np.concatenate([np.zeros(2 * rate), x[: 2 * rate], np.zeros(3 * rate), x[2 * rate:], np.zeros(2 * rate)]).astype(np.float32), rate)
    before = src.read_bytes()
    d = narration.tighten(src, tmp_path / "t.wav", 0.4)
    y, _ = narration.read_wav(tmp_path / "t.wav")
    assert d < len(x) / rate + 0.8 and max(b - a for a, b in narration.silences(y, rate, 0.1)) <= 0.45 and src.read_bytes() == before
    narration.write_wav(src, np.zeros(3 * rate, np.float32), rate)
    with pytest.raises(MediaError, match="narration"):
        narration.tighten(src, tmp_path / "t.wav", 0.4)


def test_long_scripts_are_split_at_sentences():
    parts = voice.split_text("One two three. Four five! " * 50 + "x" * 700, 300)
    assert max(map(len, parts)) <= 300 and "".join(parts).replace(" ", "") == ("One two three. Four five! " * 50 + "x" * 700).replace(" ", "")


@pytest.mark.parametrize("provider,secret,vid", [("elevenlabs", "elevenlabs_api_key", "JBFqnCBsd6RMkjVDRZzb"), ("openai", "openai_api_key", "coral")])
def test_hosted_voices(provider, secret, vid, fakes, tmp_path):
    from pydantic import SecretStr

    with pytest.raises(voice.VoiceError, match="API_KEY"):
        voice.resolve(provider, vid)
    setattr(get_settings(), secret, SecretStr("voice-key-123456"))
    assert voice.resolve(provider, vid) == (provider, vid)
    voice.synthesize("The door opened. Nobody was there.", tmp_path / "v.wav", provider, vid, 1.2)
    assert 1 < narration.probe_audio(tmp_path / "v.wav") < 4
    url, head, body = fakes.voice_requests[0]
    assert "voice-key-123456" in (head.get("xi-api-key") or head["Authorization"]) and "Nobody was there." in str(body) and "voice-key" not in url
    fakes.voice_status = 401
    with pytest.raises(voice.VoiceError, match="key was rejected"):
        voice.synthesize("Again.", tmp_path / "w.wav", provider, vid, 1)
    fakes.voice_status = 503
    with pytest.raises(RuntimeError) as e:
        voice.synthesize("Again.", tmp_path / "w.wav", provider, vid, 1)
    assert not isinstance(e.value, MediaError)  # temporary, so the job retries


def test_voice_ids_cannot_change_the_url():
    from pydantic import SecretStr

    get_settings().elevenlabs_api_key = SecretStr("voice-key-123456")
    with pytest.raises(voice.VoiceError, match="not an ElevenLabs voice id"):
        voice.resolve("elevenlabs", "../../v1/user")


# ---------------------------------------------------------------- memory and choice of material

def test_preferences_are_remembered_and_checked():
    memory.remember(O, "preference", "story.caption_size", "140")
    memory.remember(O, "preference", "story.shot_seconds", "0.7")
    st = story_service.style_for(O, {"zoom": 0})
    assert (st.caption_size, st.shot_seconds, st.zoom) == (140, 0.7, 0)
    assert story_service.style_for(O, {"caption_highlight": "none"}).caption_highlight is None
    memory.build_plan(O, {})  # clip settings are unaffected
    for key, value in (("story.caption_size", "9000"), ("story.nonsense", "1"), ("story.music", "../../etc/passwd"), ("story.caption_font", "Papyrus")):
        with pytest.raises((ValueError, FileNotFoundError)):
            memory.remember(O, "preference", key, value)


def test_the_users_own_words_are_used():
    text = "Make a story from this, big captions please:\nSo there I was, three hours in... no shield, no food & no clue. Then it hit me!"
    model = "So there I was, three hours in, no shield, no food and no clue. Then it hit me!"
    assert story_service.verbatim(model, text) == "So there I was, three hours in... no shield, no food & no clue. Then it hit me!"
    assert story_service.verbatim("A totally different script written by someone else entirely", text).startswith("A totally")


def test_missing_material_is_explained(gameplay):
    with pytest.raises(UserError, match="no narration yet"):
        story_service.create_story(O, "telegram", "42")
    with pytest.raises(UserError, match="no words"):
        story_service.create_story(O, "telegram", "42", script="!!!")
    with pytest.raises(UserError, match="no gameplay"):
        story_service.create_story("telegram:7", "telegram", "7", script="Once upon a time there was a dragon.")
    assert [v.id for v in story_service.waiting_footage(O)] == [v.id for v in gameplay]
