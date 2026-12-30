"""Typed data passed between the agent, the pipeline and the renderer."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Aspect = Literal["9:16", "16:9", "1:1"]
Framing = Literal["auto", "track", "blur", "center", "fit"]
CaptionTheme = Literal["bold", "karaoke", "box", "comic", "minimal", "none"]
Position = Literal["top", "middle", "bottom"]

OUTPUT_SIZE: dict[str, tuple[int, int]] = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}


class Word(BaseModel):
    text: str
    start: float
    end: float
    prob: float = 1.0
    speaker: int | None = None


class Sentence(BaseModel):
    index: int
    start: float
    end: float
    text: str
    speaker: int | None = None
    first_word: int
    last_word: int
    complete: bool = True  # ends with terminal punctuation


class RenderStyle(BaseModel):
    """How a clip looks and sounds."""
    model_config = ConfigDict(extra="forbid")
    aspect: Aspect = "9:16"
    framing: Framing = Field("auto", description="auto = follow the active speaker, or blurred background when no faces are visible; "
                             "track = always follow the speaker; blur = whole frame over blurred background; "
                             "center = static centre crop; fit = whole frame on a solid background")
    captions: CaptionTheme = "bold"
    caption_position: Position = "bottom"
    highlight_color: str | None = Field(None, pattern=r"^#[0-9A-Fa-f]{6}$", description="Hex colour of the spoken word, e.g. #FFD400")
    background_color: str = Field("#101014", pattern=r"^#[0-9A-Fa-f]{6}$", description="Background for framing=fit")
    progress_bar: bool = False
    watermark: str | None = Field(None, max_length=60, description="Short text shown in the top corner")
    logo: str | None = Field(None, description="Image filename inside assets/logos")
    music: str | None = Field(None, description="Audio filename inside assets/music")
    music_volume: float = Field(0.15, ge=0, le=1)
    normalize_audio: bool = True


class EditPlan(BaseModel):
    """The complete, validated plan for one clipping job."""
    model_config = ConfigDict(extra="forbid")
    clip_count: int = Field(5, ge=1, le=100)
    min_seconds: float = Field(20, ge=5, le=600)
    max_seconds: float = Field(60, ge=8, le=900)
    focus: str = Field("", max_length=1000, description="What to look for: topics, tone, people, things to avoid")
    style: RenderStyle = RenderStyle()

    @model_validator(mode="after")
    def _lengths(self):
        if self.max_seconds < self.min_seconds + 3:
            raise ValueError("max_seconds must be at least 3 seconds above min_seconds")
        return self


class Candidate(BaseModel):
    title: str
    first_sentence: int
    last_sentence: int
    start: float
    end: float
    category: str = "other"
    hook: str = ""
    reason: str = ""
    score: float = 0.0
    scores: dict[str, float] = {}


class CropKey(BaseModel):
    """Top-left corner of the crop window from time t (clip-relative seconds) onward."""
    t: float
    x: int
    y: int


class FramingPlan(BaseModel):
    mode: Literal["crop", "blur", "fit"]
    crop_w: int = 0
    crop_h: int = 0
    path: list[CropKey] = []
    face_ratio: float = 0.0
    cuts: list[float] = []
    speakers_seen: int = 0
