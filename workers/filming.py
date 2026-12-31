"""Animated scenes in a story job: have them directed, film them, and film single ones again. Used by workers/studio.py and workers/story.py."""
from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import psutil

from agent import director
from config.resources import detect
from config.settings import get_settings
from database.models import Video
from tools import scenes, timeline
from tools.ffmpeg import join
from tools.scenes import Board
from tools.story_specs import StorySpec, Tale
from tools.visuals import VisualError

log = logging.getLogger(__name__)
KEEP_DAYS = 14   # single scenes are kept that long, so that changing one does not mean filming all again
BROWSER_GB = 0.7


class Filming:
    """Mixin for StoryRunner."""

    def _scenes(self, tale: Tale, seconds, need, game, made_for) -> list[tuple[Video, float]]:
        self.stage_scenes(tale)
        try:
            v = self.film(tale, self.when)
        except VisualError:  # another source takes over: from now on this is no 3D story
            tale.board, tale.spots = {}, {}
            raise
        return [(v, v.duration)]

    def stage_scenes(self, tale: Tale, only: list[int] | None = None, wish: str = "", key: str = "board") -> None:
        """Ask for the descriptions once; a restart films the same ones."""
        if key not in self.state:
            report = self.progress("visuals", "planning the scenes")
            self.checkpoint(**{key: director.direct(self.llm, tale, only, wish, report).model_dump()})
        tale.board = self.state[key]

    @staticmethod
    def shown(tale: Tale) -> list[str]:
        """What is on screen during every sentence."""
        board = {x.number - 1: scenes.tell(x) for x in Board.model_validate(tale.board).scenes} if tale.board else {}
        return [board.get(k, x.show)[:200] for k, x in enumerate(tale.sentences)]

    def film(self, tale: Tale, when: list[tuple[float, float]]) -> Video:
        """All scenes one after the other in one video. Every scene is a file of its own first, named after its content: after a crash or a change only the missing ones are made."""
        board = Board.model_validate(tale.board)
        folder = get_settings().footage / "scenes"
        folder.mkdir(parents=True, exist_ok=True)
        numbers = [x.number - 1 for x in board.scenes if 0 < x.number <= len(when)]
        what = {x.number - 1: x for x in board.scenes}
        # Half-second steps: a sentence spoken a little slower does not need a new film.
        descs = {k: scenes.clean(what[k], board.cast, math.ceil((when[k][1] - when[k][0] + 0.15) * 2) / 2) for k in numbers}
        parts = {k: folder / f"{scenes.name_of(d)}.mp4" for k, d in descs.items()}
        self._film_missing({k: d for k, d in descs.items() if not parts[k].exists()}, parts, len(numbers))
        for p in parts.values():
            os.utime(p)
        name = hashlib.sha256("".join(parts[k].stem for k in numbers).encode()).hexdigest()[:20]
        out = get_settings().footage / f"scenes-{name}.mp4"
        if not out.exists():
            join([parts[k] for k in numbers], out, cancelled=self.cancelled)
        v = self._keep(out, "scenes:3d", out.name, {"kind": "animated for this story on this server"},
                       {"game": "", "environment": tale.look[:80], "activities": [], "look": "blocky 3D animation", "gameplay": False, "what": tale.title})
        t, tale.spots = 0.0, {}
        for k in numbers:
            long = round(descs[k]["seconds"] * get_settings().scene_fps) / get_settings().scene_fps
            tale.spots[k] = (v.id, round(t, 3), round(t + long, 3))
            t += long
        tale.origins = {k: n for k, n in tale.origins.items() if k != "scenes"} | {"scenes": len(numbers)}
        self._tidy_up(folder)
        return v

    def _film_missing(self, todo: dict[int, dict], parts: dict[int, Path], total: int) -> None:
        if not todo:
            return
        cpus = detect().threads_per_job
        crew = max(1, min(4, cpus, len(todo), int(psutil.virtual_memory().available / 2**30 / BROWSER_GB / 2)))
        report = self.progress("visuals", f"filming {len(todo)} animated scenes")
        length = sum(d["seconds"] for d in todo.values())
        queue = sorted(todo, key=lambda k: -todo[k]["seconds"])
        done, lock, halt = dict.fromkeys(todo, 0.0), threading.Lock(), threading.Event()
        began = time.monotonic()

        def work() -> None:
            stage = None
            try:
                stage = scenes.stage().__enter__()
                while not halt.is_set():
                    with lock:
                        if not queue:
                            return
                        k = queue.pop(0)
                    for again in (True, False):
                        try:
                            stage.film(todo[k], parts[k], lambda f, k=k: done.__setitem__(k, f * todo[k]["seconds"]), halt.is_set)
                            break
                        except scenes.SceneError:  # a browser that gave up: once more with a new one
                            if not again:
                                raise
                            log.warning("job %s: scene %d is filmed again", self.job.id, k + 1, exc_info=True)
                            stage.__exit__()
                            stage = None
                            stage = scenes.stage().__enter__()
            finally:
                if stage:
                    stage.__exit__()

        with ThreadPoolExecutor(crew) as pool:
            running = {pool.submit(work) for _ in range(crew)}
            try:
                while running:
                    ready, running = wait(running, timeout=1, return_when=FIRST_COMPLETED)
                    report(sum(done.values()) / length)
                    self.guard()
                    for f in ready:
                        f.result()
            except scenes.SceneError as e:
                raise VisualError(str(e)) from e
            finally:
                halt.set()
        log.info("job %s: filmed %d of %d scenes (%.0f s) in %.0f s with %d renderers", self.job.id, len(todo), total, length, time.monotonic() - began, crew)

    @staticmethod
    def _tidy_up(folder: Path) -> None:
        """Only intermediate scenes made here, never a video."""
        for p in folder.glob("*.mp4"):
            if time.time() - p.stat().st_mtime > KEEP_DAYS * 86400:
                p.unlink(missing_ok=True)

    # ------------------------------------------------ changing a finished story

    def restage(self, tale: Tale, base: StorySpec, when: list[tuple[float, float]], extra: list[str]) -> list[str]:
        """The scenes for a new version: the same ones, or others where the user wants them. -> videos to use"""
        p, old = self.plan, timeline.spans(tale.sentences, base.words, base.frames / base.style.fps)
        named = sorted({sentence_at(old, base.shots[i - 1], base.style.fps) for i in p.replace_shots})
        if extra and not named:  # new footage for the whole story: the scenes become ordinary material
            tale.board, tale.spots, tale.origins = {}, {}, {}
            return p.videos
        if extra:
            tale.board = tale.board | {"scenes": [x for x in tale.board["scenes"] if x["number"] - 1 not in named]}
            self.made_for = {k: extra for k in named}
        elif named or p.seed != base.seed or p.wishes != base.wishes:
            self.stage_scenes(tale, named or list(range(len(tale.sentences))), p.wishes)
        tale.board = self.state.get("board", tale.board)
        return [self.film(tale, when).id, *extra] if tale.board["scenes"] else extra


def sentence_at(when: list[tuple[float, float]], shot, fps: int) -> int:
    mid = (shot.f0 + shot.f1) / 2 / fps
    return next((k for k, (_, b) in enumerate(when) if mid < b), len(when) - 1)
