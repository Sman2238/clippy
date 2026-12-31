"""The Blender studio: classic blocky characters. Takes the same scene descriptions as `tools/scenes.Stage` and gives the same films.

Blender lives in its own Python environment (`BLENDER_PYTHON`) and runs `tools/blender/studio.py` as a separate process that gets
descriptions as data on its input. It inherits no secrets and is stopped with the job.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import select
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from config.settings import get_settings
from tools.ffmpeg import Cancelled, encode_jpegs

log = logging.getLogger(__name__)
STUDIO = Path(__file__).parent / "blender" / "studio.py"
VERSION = 3
SIZE = (720, 1280)


def python() -> Path:
    s = get_settings()
    return Path(s.blender_python) if s.blender_python else s.models_dir / "blender" / "bin" / "python"


def problem() -> str | None:
    if not python().is_file():
        return "Blender is not installed (see AUTONOMOUS_VIDEOS.md, Blender studio)"
    return None


class Studio:
    """One Blender process that films one scene after the other."""

    def __enter__(self) -> Studio:
        from tools.scenes import SceneError

        if why := problem():
            raise SceneError(why)
        self._dir = tempfile.TemporaryDirectory(prefix="blocky-", dir=get_settings().processing if get_settings().processing.is_dir() else None)
        env = {"PATH": "/usr/bin:/bin", "HOME": self._dir.name, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "LP_NUM_THREADS": "1"}  # one core each, several side by side
        self._p = subprocess.Popen([str(python()), "-I", str(STUDIO), "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self._dir.name, env=env, start_new_session=True)
        self._rest, self.errors, self._n = b"", [], 0
        return self

    def __exit__(self, *_) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self._p.pid, signal.SIGKILL)
        self._p.wait()
        self._p.stdin.close()
        self._p.stdout.close()
        self._dir.cleanup()

    def _lines(self, cancelled: Callable[[], bool] | None, limit: float):
        """What Blender says, line by line; it also says much that is not for us."""
        from tools.scenes import SceneError

        quiet = time.monotonic()
        while True:
            if cancelled and cancelled():
                raise Cancelled("cancelled")
            if select.select([self._p.stdout], [], [], .5)[0]:
                data = os.read(self._p.stdout.fileno(), 65536)
                if not data:
                    raise SceneError(f"Blender stopped: {' | '.join(self.errors[-3:])[:300]}")
                quiet = time.monotonic()
                *lines, self._rest = (self._rest + data).split(b"\n")
                yield from (x.decode(errors="replace") for x in lines)
            elif time.monotonic() - quiet > limit:
                raise SceneError("Blender did not answer in time")

    def film(self, desc: dict, out: Path, progress: Callable[[float], None] = lambda f: None, cancelled: Callable[[], bool] | None = None) -> Path:
        from tools.scenes import SceneError

        fps = get_settings().scene_fps
        n, self._n = max(2, round(desc["seconds"] * fps)), self._n + 1
        folder = Path(self._dir.name) / str(self._n)
        self._p.stdin.write(json.dumps({"out": str(folder), "size": SIZE, "fps": fps, "shots": [desc]}).encode() + b"\n")
        self._p.stdin.flush()
        for line in self._lines(cancelled, 180):
            if line.startswith("FRAME "):
                progress(int(line.split()[1]) / n)
            elif line.startswith("DONE "):
                report = json.loads(line[5:])
                if report["missing"]:
                    log.info("the Blender studio does not have: %s", ", ".join(report["missing"]))
                break
            elif line.startswith("FAILED "):
                raise SceneError(f"A scene could not be filmed: {line[7:300]}")
            elif line.strip() and "EGL" not in line:
                self.errors = self.errors[-20:] + [line]
        pictures = sorted(folder.glob("*.jpg"))
        if len(pictures) != n:
            raise SceneError(f"Blender made {len(pictures)} of {n} pictures")
        encode_jpegs((p.read_bytes() for p in pictures), out, fps)
        for p in pictures:
            p.unlink()
        return out
