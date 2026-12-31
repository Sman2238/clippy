"""The Blender studio. The tests that film need the bpy package (BLENDER_PYTHON) and are skipped without it."""
import importlib.util
import math
from pathlib import Path
from typing import get_args

import numpy as np
import pytest

from config.settings import get_settings
from tools import blocky, scenes
from tools.ffmpeg import Cancelled, probe, read_frames
from tests.test_scenes import actor, figure, scene

blender = pytest.mark.skipif(blocky.problem() is not None, reason="Blender not installed")
spec = importlib.util.spec_from_file_location("moves", Path(blocky.__file__).parent / "blender" / "moves.py")
moves = importlib.util.module_from_spec(spec)
spec.loader.exec_module(moves)


def test_every_action_has_a_move_and_moves_are_smooth():
    assert set(get_args(scenes.Action)) - set(moves.ACTIONS) == {"float", "knock"}  # these stand still for now
    assert set(moves.ACTIONS.values()) <= set(moves.MOVES)
    for name, move in moves.MOVES.items():
        before = move(0, 0)
        for i in range(1, 24 * 4):
            now = move(i / 24, 0)
            for joint, value in now.items():
                step = max(map(abs, np.subtract(value, before.get(joint, 0 if not isinstance(value, tuple) else (0, 0, 0))))) if isinstance(value, tuple) else abs(value - before[joint])
                assert math.isfinite(step) and step < math.radians(40), (name, joint, i)  # the fastest is the arms at take-off; more would look like a cut
            before = now


def test_the_renderer_is_a_setting(monkeypatch):
    s = get_settings()
    d = scenes.clean(scene(), [figure()], 1)
    monkeypatch.setattr(s, "scene_renderer", "browser")
    assert isinstance(scenes.stage(), scenes.Stage)
    browser = scenes.name_of(d)
    monkeypatch.setattr(s, "scene_renderer", "blender")
    assert isinstance(scenes.stage(), blocky.Studio) and scenes.name_of(d) != browser  # films are never mixed up
    monkeypatch.setattr(s, "blender_python", "/nowhere/python")
    assert "not installed" in scenes.problem()
    with pytest.raises(scenes.SceneError):
        blocky.Studio().__enter__()


@blender
def test_blender_films_a_scene_and_can_be_cancelled(tmp_path):
    seen = []
    a = scenes.clean(scene(place="village", time="night", weather="snow", figures=[actor(action="wave", facing="camera")]), [figure()], 1)
    b = scenes.clean(scene(place="shop", time="day", light="danger", figures=[actor(action="hold", holds="suitcase", label="-$4", facing="camera")], things=[scenes.Thing(kind="sign", color="gold", where="back", words="BANK", shows="", glow=False)]), [figure(extra="ski_mask", hat="none")], 1)
    with blocky.Studio() as s:
        s.film(a, tmp_path / "a.mp4", seen.append)
        s.film(b, tmp_path / "b.mp4")  # the same process, another set
        s.film(scenes.clean(scene(place="city", time="day", figures=[actor(action="fight", holds="suitcase", facing="right")], things=[scenes.Thing(kind="car", color="white", where="back", words="", shows="", glow=True)]), [figure()], 1), tmp_path / "d.mp4")
        with pytest.raises(Cancelled):
            s.film(a, tmp_path / "c.mp4", cancelled=lambda: True)
    i = probe(tmp_path / "a.mp4")
    assert (i.width, i.height, round(i.fps)) == (720, 1280, 24) and abs(i.duration - 1) < 0.05 and seen[-1] == 1 and not (tmp_path / "c.mp4").exists()
    fa, fb = ([f.astype(int) for f in read_frames(tmp_path / n, width=90, height=160)] for n in ("a.mp4", "b.mp4"))
    assert np.abs(fa[0] - fa[-1]).mean() > 1 and np.abs(fa[0] - fb[0]).mean() > 15 and fb[0][:40].mean() > fa[0][:40].mean() + 30  # it moves; day is brighter than night
    assert probe(tmp_path / "d.mp4").duration > .9
