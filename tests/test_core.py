"""Pure logic: cut points, sentences, captions, crop paths, memory."""
import pytest

from agent import analysis, memory
from tools import captions, speech, vision
from tools.specs import Candidate, CropKey, FramingPlan, RenderStyle, Word


def words_of(text, start=0.0, dur=0.4, gap=0.1, speaker=None):
    out, t = [], start
    for w in text.split():
        out.append(Word(text=w, start=round(t, 3), end=round(t + dur, 3), speaker=speaker))
        t += dur + gap
    return out


def test_sentences_split_on_punctuation_not_abbreviations():
    s = speech.build_sentences(words_of("Dr. Smith agreed. Then he left! Why did"))
    assert [x.text for x in s] == ["Dr. Smith agreed.", "Then he left!", "Why did"]
    assert [x.complete for x in s] == [True, True, False]


def test_fit_keeps_whole_sentences_and_limits():
    w = words_of(" ".join(["one two three four five six seven eight nine ten."] * 12))  # 5 s each
    s = speech.build_sentences(w)
    first, last, start, end = analysis.fit(s, w, 2, 3, 18, 30, 60)
    assert 18 <= end - start <= 30
    assert end >= w[s[last].last_word].end and start <= w[s[first].first_word].start
    assert start >= w[s[first].first_word - 1].end  # doesn't touch the previous word
    assert analysis.fit(s, w, 0, 11, 10, 20, 60)[1] < 11  # trimmed to fit
    assert analysis.fit(s, w, 5, 3, 10, 20, 60) is None
    assert analysis.fit(s, w, 0, 99, 10, 20, 60) is None


def test_fit_finishes_the_thought():
    w = words_of("alpha beta gamma. delta") + words_of("epsilon zeta eta. theta iota.", start=4.0)
    s = speech.build_sentences(w)
    assert not s[1].complete
    assert analysis.fit(s, w, 0, 1, 1.5, 30, 20)[1] == 2


def test_overlapping_candidates_are_dropped():
    c = [Candidate(title=str(i), first_sentence=0, last_sentence=0, start=a, end=b, score=x) for i, (a, b, x) in enumerate([(0, 30, 5), (10, 40, 9), (41, 70, 1)])]
    assert [k.title for k in analysis.drop_overlaps(c)] == ["1", "2"]


def test_windows_cover_everything():
    lines = ["x" * 100] * 500
    spans = analysis.windows(lines, limit=10_000)
    assert spans[0][0] == 0 and spans[-1][1] == 500
    assert all(b[0] < a[1] for a, b in zip(spans, spans[1:]))


def test_captions_cannot_be_injected_and_cover_all_words():
    w = words_of("hello {\\b1}evil world. again we go")
    ass = captions.build_ass(w, 10, RenderStyle(watermark="{\\pos(0,0)}me"))
    assert "\\pos" not in ass and "\\b1}" not in ass
    text = captions.caption_text(ass)
    assert speech.word_error_rate("hello (/b1)evil world. again we go", text) == 0


@pytest.mark.parametrize("theme", list(captions.THEMES))
def test_caption_events_never_overlap(theme):
    ass = captions.build_ass(words_of("a bb ccc dddd eeeee ffffff. g h i j k"), 6, RenderStyle(captions=theme))
    spans = [l.split(",")[1:3] for l in ass.splitlines() if l.startswith("Dialogue: 1")]
    assert spans and all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


def test_word_error_rate():
    assert speech.word_error_rate("the cat sat down", "The cat, sat up!") == 0.25


def test_quiet_split_lands_in_silence():
    import numpy as np

    a = np.random.default_rng(0).normal(0, 0.1, 40 * speech.SR).astype(np.float32)
    a[int(21 * speech.SR) : int(21.6 * speech.SR)] = 0
    (_, cut), (start, end) = speech.quiet_splits(a, chunk_s=20, slack_s=5)
    assert 21 <= cut / speech.SR <= 21.6 and start == cut and end == len(a)


def _face(cx, open_=0.0):
    import numpy as np

    return vision.Face((cx - 0.1, 0.3, 0.2, 0.3), np.full(vision.MOUTH[::-1], 100, np.float32) + np.random.default_rng(int(open_ * 1000)).normal(0, 40 * bool(open_), vision.MOUTH[::-1]))


@pytest.mark.parametrize("turns", [[(0, 4, 1), (4, 8, 2)], [(0, 8, 1)], []], ids=["diarized", "voices merged", "no diarization"])
def test_active_speaker_and_crop_jump(turns):
    samples = [[_face(0.25, i + 1 if i < 32 else 0), _face(0.75, i + 1 if i >= 32 else 0)] for i in range(64)]
    tracks = vision.build_tracks(samples, set())
    assert len(tracks) == 2
    choice = vision.active_track(tracks, 64, turns, set())
    left = next(t.id for t in tracks if t.faces[0].cx < 0.5)
    assert choice[5] == left and choice[60] != left and choice[60] is not None
    path = vision.crop_path(tracks, choice, set(), (1920, 1080), (606, 1080))
    assert len(path) == 2 and path[0].x < 400 and path[1].x > 900  # two still shots, one clean cut


def test_moving_subject_is_followed_smoothly():
    samples = [[_face(0.2 + 0.6 * i / 63, i + 1)] for i in range(64)]
    tracks = vision.build_tracks(samples, set())
    path = vision.crop_path(tracks, vision.active_track(tracks, 64, [], set()), set(), (1920, 1080), (606, 1080))
    steps = [b.x - a.x for a, b in zip(path, path[1:])]
    assert len(path) > 20 and min(steps) >= 0 and max(steps) < 60


def test_crop_commands_interpolate_glides_but_not_jumps():
    from tools.render import crop_commands

    plan = FramingPlan(mode="crop", crop_w=600, crop_h=1080, path=[CropKey(t=0, x=0, y=0), CropKey(t=0.125, x=30, y=0), CropKey(t=5, x=900, y=0)])
    out = crop_commands(plan, 10, 30).splitlines()
    assert len(out) == 5 and "crop x 20" in out[2]


def test_memory_preferences_shape_plans():
    o = "telegram:42"
    memory.remember(o, "preference", "captions", "karaoke")
    memory.remember(o, "preference", "min_seconds", "40")
    p = memory.build_plan(o, {"clip_count": 15, "max_seconds": 30, "aspect": None})
    assert (p.style.captions, p.clip_count, p.max_seconds) == ("karaoke", 15, 30) and p.min_seconds < 30
    with pytest.raises(ValueError):
        memory.remember(o, "preference", "captions", "sparkly")
    with pytest.raises(ValueError):
        memory.remember(o, "preference", "no_such_setting", "1")
    assert memory.build_plan("telegram:43", {}).style.captions == "bold"  # users don't share memory
    assert memory.forget(o, "captions") == 1


def test_split_numbers_are_rejoined():
    m = speech._CONTINUES.match
    assert m(",000") and m("%") and m("'s") and m("-time") and not m(" hello") and not m("你") and not m(".")
