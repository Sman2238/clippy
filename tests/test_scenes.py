"""3D scenes: the description, the renderer and whole jobs. The renderer is the real one; Claude is a local stand-in."""
import io
from itertools import zip_longest
from typing import get_args

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import select

from agent import autopilot, director, service, story_service
from agent.llm import LLM
from agent.service import get_job
from config.settings import get_settings
from database.models import ApiUsage, Notification, Video
from database.session import session_scope
from tools import scenes, visuals, voice
from tools.ffmpeg import probe
from tools.scenes import Actor, Figure, Scene, Stage, Thing, clean
from tools.story_specs import Sentence, StorySpec, Tale
from workers import filming, pipeline

O = "telegram:42"
film = pytest.mark.skipif(scenes.problem() is not None, reason="renderer not installed")
speaks = pytest.mark.skipif(not (get_settings().models_dir / voice.LOCAL_DIR).exists(), reason="models not downloaded")


def figure(name="leo", **k):
    return Figure(**(dict(name=name, kind="person", color="teal", second="navy", hair="short", hair_color="brown", hat="none", hat_color="red", extra="none", size="normal") | k))


def actor(name="leo", **k):
    return Actor(**(dict(name=name, action="stand", face="neutral", where="center", facing="camera", holds=None, talks=False) | k))


def thing(kind="door", **k):
    return Thing(**(dict(kind=kind, color="brown", where="right", words="", shows="", glow=False) | k))


def scene(**k):
    return Scene(**(dict(number=1, place="void", time="day", light="natural", weather="none", figures=[], things=[], crowd="", crowd_size=0, shot="medium", move="still", focus="", happens="none",
                         happens_to="") | k))


# ---------------------------------------------------------------- description

def test_a_careless_description_is_repaired():
    d = clean(scene(figures=[actor(), actor("leo"), actor("nobody"), actor("Mia", holds="car", action="hold")], things=[thing("tree", where="center"), thing("sign", words="x" * 90 + "\n\x00")],
                    focus="unicorn", happens="open", happens_to="tree", shot="over_shoulder", crowd="ghosts", crowd_size=99), [figure(), figure("mia")], 99)
    assert [a["name"] for a in d["figures"]] == ["leo", "mia"] and d["figures"][0]["where"] != d["figures"][1]["where"]
    assert d["figures"][1]["holds"] is None and d["figures"][1]["action"] == "reach"  # nobody holds a car
    assert d["things"][0]["where"] == "back" and len(d["things"][1]["words"]) <= 28 and "\n" not in d["things"][1]["words"]
    assert d["focus"] == "figure:0" and d["event"] == {"kind": "none", "on": ""} and d["crowd"] is None and d["seconds"] == 20
    empty = clean(scene(focus="leo", shot="close", happens="vanish"), [], 0.1)
    assert empty["focus"] == "" and empty["shot"] == "wide" and empty["event"]["kind"] == "none" and empty["seconds"] == 1
    d = clean(scene(figures=[actor(holds="key", action="show")], things=[thing("key"), thing("chest"), thing("mirror", shows="leo")], happens="open", focus="key"), [figure()], 3)
    assert [t["kind"] for t in d["things"]] == ["chest", "mirror"] and d["event"] == {"kind": "open", "on": "thing:0"} and d["focus"] == "figure:0" and d["things"][1]["shows"]["name"] == "leo"


def test_a_board_from_an_older_version_still_opens():
    f, s = figure().model_dump(), scene(figures=[actor()]).model_dump()
    for d, keys in ((f, ("skin", "outfit")), (s, ("crowd_face",)), (s["figures"][0], ("label",))):
        for k in keys:
            d.pop(k)
    b = scenes.Board.model_validate({"cast": [f], "scenes": [s]})
    assert (b.cast[0].outfit, b.scenes[0].crowd_face, b.scenes[0].figures[0].label) == ("shirt", "neutral", "")


def test_labels_are_short_and_readers_get_a_book():
    d = clean(scene(figures=[actor(action="read", label="a very long\nlabel indeed")]), [figure()], 3)
    assert len(d["figures"][0]["label"]) <= 12 and "\n" not in d["figures"][0]["label"] and d["figures"][0]["holds"]["kind"] == "book"


def test_only_listed_words_are_accepted():
    for bad in (dict(place="https://example.com"), dict(shot="<script>"), dict(figures=[{"name": "x"}])):
        with pytest.raises(ValidationError):
            scene(**bad)


def test_neighbouring_scenes_differ_and_names_follow_the_content():
    a, b = scenes.vary([scene(focus="leo"), scene(number=2, focus="leo")])
    assert a.shot != b.shot
    x, y = clean(scene(), [], 3), clean(scene(), [], 3)
    assert scenes.name_of(x) == scenes.name_of(y) != scenes.name_of(x | {"seconds": 4})


def tale(n):
    return Tale(title="T", description="", hashtags=[], genre="custom", fictional=True, premise="p", mood="tense", sentences=[Sentence(text=f"This is sentence {i}.", show="a door") for i in range(n)])


def test_every_sentence_gets_a_scene(fakes):
    t = tale(45)
    fakes.extra_scenes = [scene(number=900).model_dump()]
    b = director.direct(LLM(O), t)
    assert [x.number for x in b.scenes] == list(range(1, 46)) and [f.name for f in b.cast] == ["leo", "zed"] and fakes.boards == 3
    assert "cast exists already" in fakes._text(fakes.claude_requests[1]) and "additionalProperties" in str(fakes.claude_requests[0]["output_config"])
    t.board = b.model_dump()
    c = director.direct(LLM(O), t, [4], "make it snow")
    assert [x.number for x in c.scenes] == list(range(1, 46)) and [k for k in range(45) if c.scenes[k] != b.scenes[k]] == [4]
    assert "make it snow" in fakes._text(fakes.claude_requests[-1]) and "clearly different" in fakes._text(fakes.claude_requests[-1])
    # a scene the AI forgot: the camera stays where it was
    fakes._board, real = lambda body: {"cast": [], "scenes": [scene(place="farm").model_dump()]}, fakes._board
    try:
        d = director.direct(LLM(O), tale(3))
    finally:
        fakes._board = real
    assert [x.place for x in d.scenes] == ["farm"] * 3 and d.scenes[1].shot == "close"


def test_a_big_cast_is_kept(fakes, monkeypatch):
    people = [figure(f"person {i}") for i in range(12)]
    board = {"cast": [p.model_dump() for p in people], "scenes": [scene(number=i + 1, figures=[actor(p.name)], focus=p.name).model_dump() for i, p in enumerate(people)]}
    monkeypatch.setattr(fakes, "_board", lambda body: board)
    b = director.direct(LLM(O), tale(12))
    assert all(len(clean(x, b.cast, 3)["figures"]) == 1 for x in b.scenes)


# ---------------------------------------------------------------- renderer

def look(jpeg):
    return np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(float)


@film
@pytest.mark.parametrize("part", [0, 1, 2])
def test_every_word_of_the_vocabulary_can_be_drawn(part):
    """Each place, figure, thing, action, face, hat, shot, move and event at least once, without an error and with something to see."""
    lists = [scenes.Place, scenes.Kind, scenes.Action, scenes.Face, scenes.Hat, scenes.Extra, scenes.Color, scenes.Where, scenes.Facing, scenes.Item, scenes.Time, scenes.Light, scenes.Weather, scenes.Shot,
             scenes.Move, scenes.Happens, scenes.Hair, scenes.HairColor, scenes.Size, scenes.Skin, scenes.Outfit]
    n = max(len(get_args(x)) for x in lists)
    with Stage() as s:
        for i in range(part, n, 3):
            pick = lambda x, i=i: get_args(x)[i % len(get_args(x))]  # noqa: E731
            hero = figure(kind=pick(scenes.Kind), color=pick(scenes.Color), hat=pick(scenes.Hat), extra=pick(scenes.Extra), hair=pick(scenes.Hair), hair_color=pick(scenes.HairColor), size=pick(scenes.Size), skin=pick(scenes.Skin),
                          outfit=pick(scenes.Outfit))
            item = pick(scenes.Item)
            d = clean(scene(number=i, place=pick(scenes.Place), time=pick(scenes.Time), light=pick(scenes.Light), weather=pick(scenes.Weather), shot=pick(scenes.Shot), move=pick(scenes.Move),
                            happens=pick(scenes.Happens), happens_to="leo", focus="leo" if i % 2 else item, crowd="mia" if i % 5 == 0 else "", crowd_size=6, crowd_face=pick(scenes.Face),
                            figures=[actor(action=pick(scenes.Action), face=pick(scenes.Face), where=pick(scenes.Where), facing=pick(scenes.Facing), holds=sorted(scenes.PORTABLE)[i % len(scenes.PORTABLE)], talks=True, label=f"-{i}"),
                                     actor("mia", where="right")],
                            things=[thing(item, words="Hello you", shows="mia", glow=True, where="left")]), [hero, figure("mia", color="yellow")], 3)
            a, b = (look(x) for x in s.frames(d, [0.2, 1.9]))
            assert a.shape == (1280, 720, 3) and max(a.std(), b.std()) > 8 and b.mean() > 6, d
            assert np.abs(a - b).mean() > 0.05, ("nothing moves", d)
            assert not s.errors, (s.errors, d)


@film
def test_the_focus_is_in_the_picture():
    """A glowing red ball alone in the dark: wherever it stands, the camera finds it, and it sits above the captions."""
    with Stage() as s:
        for i, where in enumerate(get_args(scenes.Where)):
            for shot in ("medium", "close", "low", "wide"):
                p = look(next(s.frames(clean(scene(number=i, things=[thing("ball", color="red", where=where, glow=True)], focus="ball", shot=shot), [], 2), [1])))
                y, x = np.nonzero((p[..., 0] > 120) & (p[..., 0] > 2 * p[..., 1]))
                assert len(x) > 1500 and 150 < x.mean() < 570 and 300 < y.mean() < 760 and x.min() > 0 and x.max() < 719, (where, shot, len(x))


@film
def test_a_label_and_a_hug_are_visible():
    with Stage() as s:
        def shot(**k):
            return look(next(s.frames(clean(scene(place="living_room", focus="leo", figures=[actor(where="left", **k), actor("mia", where="right")]), [figure(), figure("mia", color="yellow")], 2), [1.5])))
        plain, label, hug = shot(), shot(label="YEAR 5"), shot(action="hug")
        red = lambda p: int(((p[:640, :, 0] > 190) & (p[:640, :, 1] < 70) & (p[:640, :, 2] < 80)).sum())  # noqa: E731
        assert red(label) > red(plain) + 500 and np.abs(hug - plain).mean() > 4 and not s.errors


@film
def test_fire_beside_a_figure_and_cracking_glass():
    with Stage() as s:
        fire = look(next(s.frames(clean(scene(place="shop", focus="leo", shot="medium", figures=[actor()], things=[thing("fire", where="back_left")]), [figure()], 2), [1.5])))
        assert not s.errors and fire.std() > 20
        jar = lambda t, happens: look(next(s.frames(clean(scene(place="shop", focus="potion", shot="close", figures=[], things=[thing("potion", where="center", glow=True)], happens=happens, happens_to="potion"), [], 2), [t])))  # noqa: E731
        lines = lambda a, b: int((np.abs(a - b).max(axis=2) > 60).sum())  # noqa: E731
        assert lines(jar(1.8, "crack"), jar(1.8, "none")) > 2000 and lines(jar(0.1, "crack"), jar(0.1, "none")) < 500 and not s.errors


@film
def test_the_renderer_is_offline_and_data_stays_data():
    with Stage() as s:
        page = s._page
        for url in ("https://example.com/", "http://127.0.0.1:5440/", "file:///etc/passwd", scenes.HOST + "../scenes.py", scenes.HOST + "%2e%2e/scenes.py"):
            assert page.evaluate("u => fetch(u).then(r => r.status, () => 'refused')", url) == "refused", url
        evil = "');window.hacked=1;//"
        list(s.frames(clean(scene(things=[thing("sign", words=evil, where="center")]), [], 1), [0]))
        assert page.evaluate("window.hacked") is None and not s.errors


@film
def test_a_scene_becomes_a_video_and_can_be_cancelled(tmp_path):
    from tools.ffmpeg import Cancelled

    d = clean(scene(place="farm", figures=[actor(action="run", facing="right")]), [figure()], 1)
    with Stage() as s:
        s.film(d, tmp_path / "a.mp4")
        i = probe(tmp_path / "a.mp4")
        assert (i.width, i.height, round(i.fps)) == (720, 1280, 24) and abs(i.duration - 1) < 0.05
        with pytest.raises(Cancelled):
            s.film(d, tmp_path / "b.mp4", cancelled=lambda: True)
        assert [p.name for p in tmp_path.iterdir()] == ["a.mp4"]


def test_without_the_renderer_the_next_source_is_used(monkeypatch):
    get_settings().visual_sources = ["scenes", "generated"]
    monkeypatch.setattr(scenes, "problem", lambda: "the 3D renderer is not installed (run the installer again)")
    assert "not installed" in visuals.problems()["scenes"]
    with pytest.raises(service.UserError, match="not installed"):
        autopilot.create(O, "telegram", "42", seconds=14)


# ---------------------------------------------------------------- whole jobs

def run(j, status="completed"):
    pipeline.run(j.id)
    j = get_job(O, j.id)
    assert j.status == status, j.error
    return j, StorySpec.model_validate(j.clips[0].spec["story"]) if j.clips else None


@pytest.fixture
def animated(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(scenes, "SIZE", (360, 640))  # full size is covered above
    s.visual_sources, s.scene_fps = ["scenes", "library", "stock", "generated"], 12
    return s


def parts():
    return {p.name for p in (get_settings().footage / "scenes").glob("*.mp4")}


@film
@speaks
def test_a_story_in_3d_survives_a_crash_and_can_be_changed(animated, fakes, monkeypatch):
    animated.qc_enabled = False
    real, crashed = filming.join, []

    def cut(*a, **k):
        if not crashed:
            crashed.append(parts())
            raise RuntimeError("power cut")
        return real(*a, **k)
    monkeypatch.setattr(filming, "join", cut)
    before = parts()
    j = autopilot.create(O, "telegram", "42", genre="roblox", topic="a door that must stay shut", seconds=10)[0]
    pipeline.run(j.id)
    assert get_job(O, j.id).status == "queued"
    j, sp = run(j)
    n = len(sp.tale.sentences)
    assert fakes.boards == 1 and fakes.written == 1 and parts() == crashed[0] and len(parts() - before) == n and sp.tale.origins == {"scenes": n}  # nothing planned or filmed twice
    assert "small animation studio" in next(t for r in fakes.claude_requests if "words in total" in (t := fakes._text(r)))
    with session_scope() as s:
        v = s.scalar(select(Video))
        assert v.source == "scenes:3d" and v.license and sp.videos == [v.id]
        assert not s.scalar(select(ApiUsage.id).where(ApiUsage.purpose.in_(("visuals", "footage", "matching"))))  # free, and Claude does not have to look at its own scenes
        assert "animated 3D scenes" in s.scalar(select(Notification.body).where(Notification.clip_id.is_(None)).order_by(Notification.id.desc()))

    def right(x):  # every shot shows the scene of the sentence that is spoken
        when = filming.timeline.spans(x.tale.sentences, x.words, x.frames / 30)
        for sh in x.shots:
            a, b = x.tale.spots[filming.sentence_at(when, sh, 30)][1:]
            assert a - 0.01 <= sh.src and sh.src + (sh.f1 - sh.f0) / 30 <= b + 0.1, (sh, a, b)
        return x
    right(sp)
    assert "walk" in sp.shots[0].what and not story_service.waiting_footage(O) and not story_service.library(O)["footage"]
    with pytest.raises(service.UserError):
        service.resolve_ref(O, "latest")  # not a video the user sent

    # captions only: the same pictures; one other shot: one new scene; new wishes: all new
    had = parts()
    _, e = run(story_service.edit_story(O, "telegram", "42", changes={"caption_size": 120})[0])
    assert e.shots == sp.shots and fakes.boards == 1 and parts() == had
    _, e = run(story_service.edit_story(O, "telegram", "42", replace_shots=[1], wishes="show the castle")[0])
    assert len(parts() - had) == 1 and right(e).tale.board["scenes"][0] != sp.tale.board["scenes"][0] and e.tale.board["scenes"][1:] == sp.tale.board["scenes"][1:]
    assert "show the castle" in fakes._text(fakes.claude_requests[-1]) and e.title == sp.title
    _, e = run(story_service.edit_story(O, "telegram", "42", reshuffle=True)[0])
    assert all(a != b for a, b in zip_longest(right(e).tale.board["scenes"][1:], sp.tale.board["scenes"][1:]))


@film
@speaks
def test_a_scene_that_does_not_fit_is_made_anew(animated, fakes):
    animated.qc_retranscribe = False
    fakes.story_reviews = [dict(footage_fit=5, replace=[1], problem="The first scene does not show the door.")]
    j, sp = run(autopilot.create(O, "telegram", "42", genre="scary", seconds=10)[0])
    c = j.clips[0]
    assert fakes.boards == 2 and c.renders == 2 and c.quality["scorecard"]["passed"], c.quality
    assert "does not show the door" in next(fakes._text(r) for r in reversed(fakes.claude_requests) if "for sentences" in fakes._text(r))
    assert len(sp.videos) == 1 and {s.video for s in sp.shots} == set(sp.videos) and sp.tale.spots[0][0] == sp.videos[0]


@speaks
def test_a_renderer_that_fails_leaves_the_story_to_other_sources(animated, fakes, gameplay, monkeypatch):
    animated.qc_enabled = False
    monkeypatch.setattr(scenes, "problem", lambda: None)

    def broken(self):
        raise scenes.SceneError("The 3D renderer could not start: no library")
    monkeypatch.setattr(Stage, "__enter__", broken)
    fakes.boards = 4  # scenes no other test has filmed, or the finished files would be used
    _, sp = run(autopilot.create(O, "telegram", "42", genre="roblox", seconds=10)[0])
    assert sp.tale.origins == {"library": 2} and not sp.tale.board and not sp.tale.spots and {s.video for s in sp.shots} <= {v.id for v in gameplay}


@film
@speaks
def test_own_footage_can_replace_scenes(animated, fakes, gameplay):
    animated.qc_enabled = False
    _, sp = run(autopilot.create(O, "telegram", "42", seconds=10)[0])
    _, e = run(story_service.edit_story(O, "telegram", "42", replace_shots=[1], add_videos=[gameplay[0].id])[0])
    assert e.shots[0].video == gameplay[0].id and fakes.boards == 1 and e.shots[-1].video != gameplay[0].id and e.shots[-1].what == sp.shots[-1].what
    _, e = run(story_service.edit_story(O, "telegram", "42", sp and "latest", add_videos=[gameplay[1].id])[0])
    assert gameplay[1].id in {s.video for s in e.shots} and not e.tale.board
