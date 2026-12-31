"""Typed data for Gaming Story Mode. Defaults were measured from the reference video (see GAMING_STORY_MODE.md)."""
from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from tools.specs import Word

HEX = r"^#[0-9A-Fa-f]{6}$"
SIZE = (1080, 1920)
MIN_SHOT = 0.5   # seconds; shorter reads as a flash, not a cut
VoiceProvider = Literal["local", "elevenlabs", "openai"]
Mood = Literal["tense", "scary", "mysterious", "epic", "funny", "happy", "calm", "emotional"]
Effect = Literal["whoosh", "impact", "riser", "pop", "ding", "sting", "heartbeat", "glitch"]
Beat = Literal["setup", "build", "reveal", "twist", "punchline", "calm"]
Delivery = Literal["neutral", "excited", "tense", "whisper", "funny", "sad"]
Genre = Literal["roblox", "minecraft", "scary", "mystery", "funny", "facts", "custom"]
Origin = Literal["scenes", "generated", "library", "stock"]
Speaker = Literal["narrator", "man", "woman", "old_man", "old_woman", "boy", "girl", "villain"]
DEFAULT_SECONDS = 110  # of a video the agent invents
MOODS, EFFECTS, GENRES = get_args(Mood), get_args(Effect), get_args(Genre)


class StoryStyle(BaseModel):
    """Everything adjustable about a story video. Field descriptions are shown to the model and in /settings story."""
    model_config = ConfigDict(extra="forbid")
    captions: bool = True
    caption_font: str = Field("Nunito Black", max_length=60, description="Font family from list_assets")
    caption_size: int = Field(104, ge=30, le=240, description="Caption size in pixels on a 1080-wide video. 'Bigger' is about +30%")
    caption_y: float = Field(58, ge=8, le=92, description="Height of the caption centre in percent from the top: 20 top, 50 middle, 58 default, 75 bottom")
    caption_words: int = Field(1, ge=1, le=5, description="Words shown at once; 1 = strictly word by word")
    caption_case: Literal["lower", "upper", "as_written"] = Field("lower", description="lower keeps words written in ALL CAPS as emphasis")
    caption_color: str = Field("#FFFFFF", pattern=HEX)
    caption_highlight: str | None = Field(None, pattern=HEX, description="Colour of the spoken word when caption_words > 1")
    caption_outline: float = Field(7, ge=0, le=24, description="Outline thickness in pixels")
    caption_outline_color: str = Field("#000000", pattern=HEX)
    caption_shadow: float = Field(4, ge=0, le=20)
    caption_animation: Literal["pop", "bounce", "fade", "none"] = "pop"
    shot_seconds: float = Field(0.95, ge=0.5, le=8, description="Average time between cuts. Faster cuts = smaller. 0.7 frantic, 0.95 default, 1.6 medium, 2.6 calm")
    zoom: float = Field(5, ge=0, le=15, description="Slow push-in, percent per second. 0 = off")
    fps: Literal[30, 60] = 30
    max_pause: float = Field(0.45, ge=0.1, le=5, description="Longer silences in the narration are shortened to this many seconds")
    game_volume: float = Field(0, ge=0, le=1, description="Loudness of the gameplay's own sound under the voice; 0 = off, 0.15 = faint")
    music: str | None = Field(None, description="File name from list_assets, or an original track by mood: mood:tense, mood:scary, mood:mysterious, mood:epic, mood:funny, mood:happy, mood:calm, mood:emotional")
    music_volume: float = Field(0.12, ge=0, le=1, description="0 = no music")
    music_build: bool = Field(False, description="The music starts softly and grows until the last second")
    effects_volume: float = Field(0.5, ge=0, le=1, description="Sound effects on important moments; 0 = none")
    voice_provider: VoiceProvider | None = Field(None, description="Who speaks a written script; unset = the server's default")
    voice: str | None = Field(None, max_length=80, description="Voice name (local, openai) or voice id (elevenlabs)")
    voice_speed: float = Field(1.1, ge=0.7, le=1.5)
    voice_energy: Literal["calm", "normal", "energetic"] = "normal"
    watermark: str | None = Field(None, max_length=60)


NULLABLE = {k for k, f in StoryStyle.model_fields.items() if f.default is None}


class Brief(BaseModel):
    """What to invent. Everything else is up to the agent."""
    genre: Genre = "custom"
    topic: str = Field("", max_length=500)
    seconds: int = Field(DEFAULT_SECONDS, ge=10, le=180)
    visuals: list[Origin] | None = None  # None = every configured source, in the configured order
    nonce: str = ""                      # tells apart several videos asked for at once


class Cue(BaseModel):
    t: float
    sound: Effect


class Sentence(BaseModel):
    """One sentence of a written story, with its direction."""
    text: str
    show: str = ""          # what should be on screen
    search: str = ""        # two to four plain words for a stock library
    beat: Beat = "build"
    delivery: Delivery = "neutral"
    sound: Effect | None = None
    speaker: Speaker = "narrator"  # whose voice
    take: int = 0           # raised to have the sentence recorded again


class Tale(BaseModel):
    """A story the agent wrote itself."""
    title: str
    description: str
    hashtags: list[str]
    genre: Genre
    topic: str = ""
    fictional: bool
    premise: str
    mood: Mood
    look: str = ""          # the common visual style of generated pictures
    seconds: int = 45       # the length that was asked for
    sentences: list[Sentence]
    scores: dict = {}       # the script editor's verdict
    credits: list[str] = []
    origins: dict[str, int] = {}  # where the footage came from
    spots: dict[int, tuple[str, float, float]] = {}  # sentence -> the video and stretch generated for it
    board: dict = {}        # the description of its 3D scenes (tools.scenes.Board)


class StoryPlan(BaseModel):
    """What one story job was asked to do."""
    model_config = ConfigDict(extra="forbid")
    videos: list[str] = Field(max_length=40)  # video ids, or links/paths that the job registers first
    narration: str | None = None  # narration id
    script: str | None = Field(None, max_length=20000)
    style: StoryStyle = StoryStyle()
    seed: int = 1
    brief: Brief | None = None       # autonomous: write the story and find the pictures too
    respeak: list[int] = []          # 1-based sentences of base_clip to record again
    base_clip: str | None = None     # the version this one changes
    replace_shots: list[int] = []    # 1-based shot numbers of base_clip that need other footage
    wishes: str = Field("", max_length=1000)


class Moment(BaseModel):
    """One sampled instant of gameplay and what is known about it."""
    video: str
    t: float
    a: float  # the uncut stretch of footage it lies in
    b: float
    motion: float = 0      # 0..1, relative to the rest of this video
    loud: float = 0        # 0..1, relative
    light: float = 0.5     # mean brightness 0..1
    look: list[float] = []  # coarse colour layout, for telling views apart
    what: str = ""
    kind: str = "gameplay"
    interest: float = 5    # 0..10


class Shot(BaseModel):
    f0: int  # output frames [f0, f1)
    f1: int
    video: str
    src: float           # start in the source, seconds
    line: int = 0        # narration line it illustrates
    punch: float = 1.0   # static crop-in
    cx: float = 0.5      # horizontal centre of the crop, 0..1
    move: Literal["in", "out", "still"] = "in"
    enter: Literal["cut", "snap", "flash"] = "cut"
    reuse: int = 0       # how often this stretch had been shown before
    what: str = ""


class StorySpec(BaseModel):
    """A finished project: together with the source files this reproduces the video exactly."""
    version: int = 1
    title: str
    style: StoryStyle
    videos: list[str]
    narration: str
    generated: bool = False  # the narration was made from the script, so a new voice can be applied
    script: str | None = None
    seed: int = 1
    wishes: str = ""
    tale: Tale | None = None
    cues: list[Cue] = []
    words: list[Word]
    frames: int
    shots: list[Shot]
    banned: list[tuple[str, float, float]] = []  # footage ruled out by quality control or the user
