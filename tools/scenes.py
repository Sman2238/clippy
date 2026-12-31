"""Animated 3D scenes made on this server. Claude describes a scene with words from fixed lists; `clean` checks it, tools/stage builds and films it.

The renderer is the bundled Chromium with software 3D. It loads only the files in tools/stage, has no network, and gets the description as data, never as code."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import ClassVar, Literal, get_args

from pydantic import BaseModel, Field, model_validator

from config.settings import get_settings
from tools.ffmpeg import Cancelled, MediaError, encode_jpegs

log = logging.getLogger(__name__)


class SceneError(MediaError):
    """The renderer failed."""


STAGE = Path(__file__).parent / "stage"
VERSION = 3  # part of every file name: raise it when tools/stage changes how scenes look
SIZE = (720, 1280)
MAX_FIGURES, MAX_THINGS, MAX_CROWD = 4, 5, 10
HOST = "http://stage.invalid/"  # answered by us, never looked up

Kind = Literal["person", "zombie", "skeleton", "ghost", "robot", "alien", "shadow", "monster", "snowman", "chicken", "cat", "dog", "pig", "cow", "wolf", "dragon", "spider"]
Color = Literal["red", "orange", "yellow", "green", "teal", "blue", "navy", "purple", "pink", "brown", "black", "gray", "white", "gold"]
Hat = Literal["none", "cap", "beanie", "top_hat", "crown", "helmet", "witch_hat", "santa_hat", "hood", "headphones"]
Extra = Literal["none", "glasses", "sunglasses", "beard", "moustache", "cape", "backpack", "scarf", "tie", "ski_mask"]
Hair = Literal["short", "long", "spiky", "curly", "bun", "ponytail", "none"]
HairColor = Literal["black", "brown", "blond", "red", "white", "gray", "blue", "pink", "green"]
Skin = Literal["light", "tan", "brown", "dark"]
Outfit = Literal["shirt", "striped", "sweater", "hoodie", "plaid", "suit", "dress", "overalls", "coat", "uniform", "pajamas"]
Size = Literal["small", "normal", "big", "giant"]
Place = Literal["forest", "snow", "beach", "underwater", "desert", "mountain", "village", "farm", "city", "graveyard", "cave", "castle", "hallway", "bedroom", "living_room", "kitchen", "classroom",
                "laboratory", "elevator", "space", "game_world", "sky_island", "ship_deck", "town", "town_square", "park",
                "hospital", "bathroom", "stage", "chapel", "shop", "void"]
Time = Literal["day", "sunset", "night", "dawn"]
Light = Literal["natural", "warm", "cold", "spooky", "danger", "magic", "dark"]
Weather = Literal["none", "snow", "rain", "fog", "leaves", "bubbles", "embers", "confetti", "sparkles", "hearts", "notes", "petals", "fireworks"]
Action = Literal["stand", "walk", "run", "sneak", "jump", "wave", "point", "reach", "show", "hold", "sit", "sleep", "hide", "look_around", "look_up", "look_down", "dance", "fall", "float", "fight", "work",
                 "knock", "cry", "laugh", "cheer", "tremble", "creep", "hug", "clap", "nod", "kneel", "read"]
Face = Literal["neutral", "happy", "sad", "scared", "angry", "surprised", "evil", "asleep", "laughing", "loving", "crying"]
Where = Literal["left", "center", "right", "back_left", "back", "back_right", "far", "front_left", "front_right"]
Facing = Literal["camera", "left", "right", "away", "other"]
Item = Literal["door", "chest", "key", "diamond", "coin", "phone", "computer", "tv", "sign", "poster", "letter", "book", "present", "button", "lamp", "lantern", "table", "chair", "bed", "sofa", "tree", "pine",
               "christmas_tree", "campfire", "fireplace", "car", "clock", "trophy", "crown", "egg", "cake", "food", "sword", "portal", "gravestone", "box", "mirror", "window", "ship", "rocket", "ladder", "potion",
               "ball", "fence", "house", "bomb", "skull", "footprints", "eyes", "cage", "pumpkin", "stairs", "lever", "camera", "fridge", "bathtub", "suitcase", "calendar", "microphone", "monument",
               "bench", "flowers", "plant", "balloons", "hospital_bed", "blanket", "shelf", "bus_stop",
               "bicycle", "bucket", "fire"]
Shot = Literal["wide", "medium", "close", "extreme", "low", "high", "over_shoulder"]
Move = Literal["push_in", "pull_back", "slide", "orbit", "rise", "shake", "still"]
Happens = Literal["none", "open", "appear", "vanish", "grow", "approach", "turn_around", "shake", "crack", "explosion", "lightning", "lights_out", "flicker"]
PORTABLE = {"key", "diamond", "coin", "phone", "letter", "book", "present", "lantern", "trophy", "crown", "egg", "cake", "food", "sword", "potion", "ball", "bomb", "skull", "pumpkin", "flowers", "suitcase", "plant", "blanket"}
SPEAKS = {"sign", "poster", "letter", "book", "gravestone", "box", "door", "button", "computer", "tv", "phone", "calendar", "monument", "suitcase", "shelf", "bus_stop"}  # can carry words
SHOWS = {"computer", "tv", "phone", "mirror", "poster", "window"}  # can show a figure
OPENS = {"door", "chest", "button", "lever", "rocket", "fridge"}
BIG = {"car", "house", "ship", "rocket", "tree", "pine", "stairs"}


class _Filled(BaseModel):
    """Stories made before a field existed can still be changed: `OLD` fills the gap. For Claude every field is required."""
    OLD: ClassVar[dict] = {}

    @model_validator(mode="before")
    @classmethod
    def _fill(cls, v):
        return cls.OLD | v if isinstance(v, dict) else v


class Figure(_Filled):
    """One character; looks the same in every scene."""
    OLD = {"skin": "light", "outfit": "shirt"}
    name: str = Field(description="Short lowercase name used in the scenes, e.g. leo")
    kind: Kind = Field(description="shadow = a black figure with red eyes")
    color: Color = Field(description="Clothes, fur or body")
    second: Color = Field(description="Trousers, or the second fur colour")
    skin: Skin
    outfit: Outfit = Field(description="Only people wear it. uniform = doctor or nurse; dress also for a bride")
    hair: Hair
    hair_color: HairColor
    hat: Hat
    hat_color: Color = Field(description="Also the colour of cape, scarf, tie and backpack")
    extra: Extra
    size: Size = Field(description="small = a child")


class Actor(_Filled):
    OLD = {"label": ""}
    name: str = Field(description="A name from the cast")
    action: Action = Field(description="show = holds something up high; hold = holds something in front; creep = tilts its head slowly; work = types or crafts; hug = holds the other figure, or a thing if it is alone; read needs holds = book or letter")
    face: Face
    where: Where
    facing: Facing = Field(description="other = towards the other figure or thing")
    holds: Item | None = Field(description="A small thing in the hand, or null")
    talks: bool = Field(description="Its mouth moves: true while this figure says the sentence")
    label: str = Field(description="Up to 12 characters floating above its head, for a number or a change the story is about, e.g. -1 or YEAR 5; empty for none")


class Thing(BaseModel):
    kind: Item
    color: Color
    where: Where
    words: str = Field(description="Up to 24 characters written on it or on its screen; empty for none")
    shows: str = Field(description="For computer, tv, phone, mirror, poster, window: the cast name seen in it; else empty")
    glow: bool


class Scene(_Filled):
    OLD = {"crowd_face": "neutral"}
    number: int = Field(description="The sentence it belongs to")
    place: Place
    time: Time
    light: Light
    weather: Weather
    figures: list[Actor] = Field(description="0 to 3 who matter in this scene")
    things: list[Thing] = Field(description="0 to 4 that matter in this scene")
    crowd: str = Field(description="Cast name of a crowd in the background, or empty")
    crowd_size: int = Field(description="0 to 10")
    crowd_face: Face
    shot: Shot
    move: Move
    focus: str = Field(description="What the camera looks at: a figure's name or the kind of a thing in this scene")
    happens: Happens = Field(description="One event in the middle of the scene")
    happens_to: str = Field(description="The figure's name or kind of thing it happens to, or empty")


class Board(BaseModel):
    """Everything needed to film a story again."""
    cast: list[Figure] = []
    scenes: list[Scene] = []


# ---------------------------------------------------------------- checking

def _words(text: str) -> str:
    return re.sub(r"\s+", " ", "".join(c for c in text if c.isprintable())).strip()[:28]


def clean(scene: Scene, cast: list[Figure], seconds: float) -> dict:
    """The description the stage gets. Whatever does not fit together is repaired or left out, so a careless description still gives a picture."""
    by = {f.name.strip().lower(): f for f in cast}
    figures, things, taken = [], [], set()
    for a in scene.figures:
        f = by.get(a.name.strip().lower())
        if not f or len(figures) == MAX_FIGURES or any(x["name"] == f.name for x in figures):
            continue
        act = a.model_dump()
        if f.kind == "ghost" and a.action in ("walk", "run", "sneak"):
            act["action"] = "float"
        if a.action in ("hold", "show") and a.holds not in PORTABLE:
            act["action"] = "reach" if a.action == "hold" else "cheer"
        act["holds"] = {"kind": a.holds, "color": "gold" if a.holds in ("key", "coin", "crown") else "blue" if a.holds in ("diamond", "potion") else "brown" if a.holds == "suitcase" else "red", "words": "", "glow": False} if a.holds in PORTABLE else None
        act["label"] = _words(a.label)[:12]
        if a.action == "read" and not act["holds"]:
            act["holds"] = {"kind": "book", "color": "red", "words": "", "glow": False}
        where = a.where
        if where in taken:
            where = next((w for w in ("center", "left", "right", "back", "back_left", "back_right", "front_left", "front_right") if w not in taken), where)
        taken.add(where)
        figures.append(f.model_dump() | act | {"where": where, "name": f.name})
    held = {a["holds"]["kind"] for a in figures if a["holds"]}
    for t in scene.things:
        if len(things) == MAX_THINGS or (t.kind in held and t.kind in PORTABLE):
            continue
        shown = by.get(t.shows.strip().lower()) if t.kind in SHOWS else None
        where = t.where
        if t.kind in BIG and where in ("center", "front_left", "front_right", "left", "right") and figures:  # would hide the figures
            where = {"left": "back_left", "front_left": "back_left", "right": "back_right", "front_right": "back_right"}.get(where, "back")
        things.append({"kind": t.kind, "color": t.color, "where": where, "words": _words(t.words) if t.kind in SPEAKS else "", "glow": t.glow, "shows": None})
        if shown:
            twin = next((a for a in figures if a["name"] == shown.name), None)
            things[-1]["shows"] = shown.model_dump() | {"action": twin["action"] if twin and t.kind == "mirror" and twin["action"] not in ("walk", "run", "sneak", "sleep") else "stand", "face": twin["face"] if twin else "neutral"}

    def find(name: str, only: set[str] | None = None) -> str:
        n = name.strip().lower()
        for i, a in enumerate(figures):
            if a["name"].lower() == n and only is None:
                return f"figure:{i}"
        for i, t in enumerate(things):
            if t["kind"] == n and (only is None or n in only):
                return f"thing:{i}"
        for i, a in enumerate(figures):  # something in a hand: look at the one who holds it
            if a["holds"] and a["holds"]["kind"] == n and only is None:
                return f"figure:{i}"
        return ""

    focus = find(scene.focus) or ("figure:0" if figures else "thing:0" if things else "")
    kind, on = scene.happens, find(scene.happens_to, OPENS if scene.happens == "open" else None)
    if kind == "open" and not on:
        on = next((f"thing:{i}" for i, t in enumerate(things) if t["kind"] in OPENS), "")
    if kind in ("open", "appear", "vanish", "grow", "approach", "turn_around", "shake", "crack") and not on:
        on = focus if kind != "open" else ""
        kind = kind if on else "none"
    if kind in ("approach", "turn_around") and not on.startswith("figure"):
        kind = "none"
    shot = scene.shot
    if shot == "over_shoulder" and (len(figures) < 2 and not (figures and focus.startswith("thing"))):
        shot = "medium"
    if not focus:
        shot = "wide"
    crowd = by.get(scene.crowd.strip().lower())
    return {"place": scene.place, "time": scene.time, "mood": scene.light, "weather": scene.weather, "figures": figures, "things": things,
            "crowd": crowd.model_dump() | {"count": max(2, min(MAX_CROWD, scene.crowd_size)), "action": "stand", "face": scene.crowd_face} if crowd and scene.crowd_size > 0 else None,
            "shot": shot, "move": scene.move, "focus": focus, "event": {"kind": kind, "on": on}, "seconds": round(max(1.0, min(20.0, seconds)), 2), "seed": scene.number}


def vary(scenes: list[Scene], only: set[int] | None = None) -> list[Scene]:
    """Neighbouring scenes that would look the same get another distance. With `only`, scenes with other numbers are left alone."""
    other = {"wide": "medium", "medium": "close", "close": "low", "extreme": "medium", "low": "medium", "high": "medium", "over_shoulder": "close"}
    look = lambda x: (x.place, x.shot, x.focus.lower())  # noqa: E731
    out = list(scenes)
    for i, x in enumerate(out):
        if only is None or x.number in only:
            near = [look(out[k]) for k in (i - 1, *([i + 1] if only is not None else [])) if 0 <= k < len(out)]
            for _ in range(2):
                if look(x) in near:
                    x = x.model_copy(update={"shot": other[x.shot]})
            out[i] = x
    return out


def tell(scene: Scene) -> str:
    """The scene in a few words, for shot lists and the quality check."""
    who = ", ".join(f"{a.name} ({a.action})" for a in scene.figures)
    what = ", ".join(t.kind + (f" “{_words(t.words)}”" if t.words and t.kind in SPEAKS else "") for t in scene.things)
    return "; ".join(x for x in (scene.place.replace("_", " "), who, what) if x)[:200]


# ---------------------------------------------------------------- filming

def browser_home() -> Path | None:
    """Where the installer put the renderer; None = Playwright's own choice."""
    own = get_settings().models_dir / "browser"
    return own if own.is_dir() else None


def problem() -> str | None:
    """Why scenes cannot be made here."""
    if get_settings().scene_renderer == "blender":
        from tools import blocky
        return blocky.problem()
    root = browser_home() or Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache/ms-playwright")
    if not any(root.glob("chromium_headless_shell-*")):
        return "the 3D renderer is not installed (run the installer again)"
    try:
        import playwright  # noqa: F401
    except ImportError:
        return "the 3D renderer is not installed (run the installer again)"
    return None


def _studio() -> list:
    from tools import blocky
    return ["blender", blocky.VERSION] if get_settings().scene_renderer == "blender" else []


def stage() -> Stage:
    """The renderer chosen in the settings; both take the same descriptions."""
    from tools import blocky
    return blocky.Studio() if get_settings().scene_renderer == "blender" else Stage()


def name_of(desc: dict) -> str:
    """The same description always gives the same film, so a finished one is not made again."""
    return hashlib.sha256(json.dumps([VERSION, *_studio(), SIZE, get_settings().scene_fps, desc], sort_keys=True).encode()).hexdigest()[:32]


class Stage:
    """One browser. Use it in a `with` block, in the thread that made it."""

    def __enter__(self) -> Stage:
        from playwright.sync_api import sync_playwright

        if home := browser_home():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(home)
        self._pw = None
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--disable-dev-shm-usage"])
            self._page = self._browser.new_context(offline=False, service_workers="block").new_page()
            self._page.set_default_timeout(90_000)
            self.errors: list[str] = []
            self._page.on("pageerror", lambda e: self.errors.append(str(e)[:300]))
            self._page.route("**/*", self._serve)
            self._page.goto(HOST + "stage.html")
            self._page.wait_for_function("window.stage")
            self._page.evaluate("([w, h]) => stage.size(w, h)", list(SIZE))
        except Exception as e:  # noqa: BLE001 - whatever it is, other picture sources can still be used
            self.__exit__()
            raise SceneError(f"The 3D renderer could not start: {(str(e).splitlines() or [type(e).__name__])[0][:200]}") from e
        return self

    def __exit__(self, *_) -> None:
        for close in (getattr(getattr(self, "_browser", None), "close", None), getattr(self._pw, "stop", None)):
            try:
                if close:
                    close()
            except Exception as e:  # noqa: BLE001 - it may be gone already
                log.debug("closing the renderer: %s", e)

    @staticmethod
    def _serve(route) -> None:
        """Only the stage's own files exist for the page."""
        url = route.request.url
        f = (STAGE / url.removeprefix(HOST)).resolve() if url.startswith(HOST) else None
        if f and f.is_relative_to(STAGE) and f.is_file():
            route.fulfill(body=f.read_bytes(), content_type={".js": "text/javascript", ".html": "text/html"}.get(f.suffix, "text/plain"))
        else:
            route.abort()

    def frames(self, desc: dict, times: Iterator[float] | list[float]) -> Iterator[bytes]:
        from playwright.sync_api import Error

        try:
            self._page.evaluate("d => stage.load(d)", desc)
            for t in times:
                yield base64.b64decode(self._page.evaluate("t => stage.frame(t)", t))
        except Error as e:
            raise SceneError(f"A 3D scene could not be drawn: {str(e).splitlines()[0][:200]}") from e

    def film(self, desc: dict, out: Path, progress: Callable[[float], None] = lambda f: None, cancelled: Callable[[], bool] | None = None) -> Path:
        fps = get_settings().scene_fps
        n = max(2, round(desc["seconds"] * fps))

        def feed():
            for i, jpeg in enumerate(self.frames(desc, (k / fps for k in range(n)))):
                if cancelled and cancelled():
                    raise Cancelled("cancelled")
                progress((i + 1) / n)
                yield jpeg
        encode_jpegs(feed(), out, fps)
        return out


VOCABULARY = "\n".join(f"{name}: {', '.join(get_args(kind))}" for name, kind in (("places", Place), ("figures", Kind), ("things", Item), ("weather", Weather)))


def main() -> None:
    """python -m tools.scenes: draws one test scene and says how fast this server is."""
    import sys
    import time

    if why := problem():
        sys.exit(why)
    leo = Figure(name="leo", kind="person", color="teal", second="navy", hair="short", hair_color="brown", hat="none", hat_color="red", extra="none", size="normal")
    d = clean(Scene(number=1, place="village", time="day", light="natural", weather="none", figures=[Actor(name="leo", action="wave", face="happy", where="center", facing="camera", holds=None, talks=False)],
                    things=[], crowd="", crowd_size=0, shot="medium", move="still", focus="leo", happens="none", happens_to=""), [leo], 1)
    try:
        with Stage() as s:
            t, pictures = time.monotonic(), list(s.frames(d, [k / 10 for k in range(10)]))
            if s.errors or min(map(len, pictures)) < 10_000:
                sys.exit(f"the 3D renderer draws nothing useful: {s.errors[:1]}")
            print(f"3D scenes work: {(time.monotonic() - t) / len(pictures) * get_settings().scene_fps:.1f} s of work per second of film on one browser")
    except SceneError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
