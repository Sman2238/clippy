"""Word-by-word captions. Every word appears on the exact frame it is spoken."""
from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from config.settings import get_settings
from tools.captions import ass_color, escape
from tools.specs import Word
from tools.story_specs import SIZE, StoryStyle

ANIMATION = {
    "pop": r"\fscx85\fscy85\t(15,50,\fscx103\fscy103)\t(50,110,\fscx100\fscy100)",
    "bounce": r"\fscx60\fscy60\t(0,70,\fscx118\fscy118)\t(70,140,\fscx95\fscy95)\t(140,190,\fscx100\fscy100)",
    "fade": r"\fad(70,0)",
    "none": "",
}
HOLD = 0.35  # a word stays up across a pause no longer than this


@lru_cache(maxsize=1)
def fonts() -> dict[str, Path]:
    """Family name -> file, for every font in assets/fonts."""
    out = {}
    for p in sorted((get_settings().assets_dir / "fonts").glob("*.[to]tf")):
        family, style = ImageFont.truetype(str(p), 20).getname()
        out[f"{family} {style}" if style not in ("Regular", "") and style not in family else family] = p
    return out


def font_file(name: str) -> tuple[str, Path]:
    match = next((k for k in fonts() if k.lower() == name.strip().lower()), None)
    if not match:
        raise ValueError(f"There is no font {name!r}. Available: {', '.join(fonts())}")
    return match, fonts()[match]


def text_width(text: str, font: Path, size: int) -> float:
    """Width in pixels as libass draws it: its size means ascent plus descent, not the em."""
    f = ImageFont.truetype(str(font), 200)
    up, down = f.getmetrics()
    return f.getlength(text) * size / (up + down)


def shown(text: str, style: StoryStyle) -> str:
    t = escape(text).strip("\"“”*_()[]")
    if style.caption_case != "as_written":
        t = re.sub(r"(?<!\.)[.,;:…—–-]+$", "", t.replace("...", ""))
    if style.caption_case == "upper":
        return t.upper()
    if style.caption_case == "lower":
        letters = re.sub(r"[^A-Za-z]", "", t)
        return t if len(letters) > 1 and letters.isupper() else t.lower()
    return t


def cs(frame: int, fps: int) -> str:
    """ASS counts hundredths; round down so the event has begun when its first frame is drawn."""
    n = math.floor(frame * 100 / fps + 1e-6)
    return f"{n // 360000}:{n // 6000 % 60:02d}:{n // 100 % 60:02d}.{n % 100:02d}"


def schedule(words: list[Word], frames: int, style: StoryStyle) -> list[tuple[int, int, list[str], int]]:
    """-> [(first frame, end frame, words on screen, how many of them have been spoken)]"""
    fps = style.fps
    items = [(round(w.start * fps), round(w.end * fps), t, bool(re.search(r"[.!?…]", w.text[-2:]))) for w in words if (t := shown(w.text, style))]
    merged: list[list] = []
    for i, (a, b, t, stop) in enumerate(items):
        nxt = items[i + 1][0] if i + 1 < len(items) else frames
        if merged and merged[-1][4]:  # the previous word was too short to be read alone
            merged[-1][2] += " " + t
            merged[-1][1], merged[-1][3], merged[-1][4] = b, stop, nxt - merged[-1][0] < 0.07 * fps
        else:
            merged.append([a, b, t, stop, nxt - a < 0.07 * fps and i + 1 < len(items)])
    out = []
    group: list[list] = []
    for i, it in enumerate(merged):
        if group and (len(group) >= style.caption_words or group[-1][3] or it[0] - group[-1][1] > HOLD * fps):
            group = []
        group.append(it)
        nxt = merged[i + 1][0] if i + 1 < len(merged) else frames
        end = nxt if nxt - it[1] <= HOLD * fps else it[1] + round(0.12 * fps)
        size, prev = 0, it
        for later in merged[i - len(group) + 1:]:
            if size and (size >= style.caption_words or prev[3] or later[0] - prev[1] > HOLD * fps):
                break
            size, prev = size + 1, later
        texts = [m[2] for m in merged[i - len(group) + 1: i - len(group) + 1 + size]]
        if min(end, frames) > max(0, it[0]):
            out.append((max(0, it[0]), min(end, frames), texts, len(group)))
    return out


def build(words: list[Word], frames: int, style: StoryStyle) -> str:
    W, H = SIZE
    name, file = font_file(style.caption_font)
    y = round(H * style.caption_y / 100)
    head = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,"
            "ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
            f"Style: Word,{name},{style.caption_size},{ass_color(style.caption_color)},&H000000FF,{ass_color(style.caption_outline_color)},"
            f"&H50000000,0,0,0,0,100,100,0,0,1,{style.caption_outline:g},{style.caption_shadow:g},5,60,60,0,1",
            f"Style: Mark,Poppins ExtraBold,34,{ass_color('#FFFFFF', 0x50)},&H000000FF,{ass_color('#000000', 0x90)},&HFF000000,0,0,0,0,100,100,0,0,1,2,0,8,48,48,150,1",
            "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
    ev = []
    if style.watermark:
        ev.append(f"Dialogue: 5,{cs(0, style.fps)},{cs(frames, style.fps)},Mark,,0,0,0,,{escape(style.watermark)}")
    if style.captions:
        for f0, f1, texts, spoken in schedule(words, frames, style):
            wide = text_width(" ".join(texts), file, style.caption_size) + 2 * style.caption_outline
            room = W * 0.9
            size = style.caption_size if wide <= room or len(texts) > 1 else int(style.caption_size * room / wide)
            longest = max(text_width(t, file, style.caption_size) for t in texts) + 2 * style.caption_outline
            if len(texts) > 1 and longest > room:
                size = int(style.caption_size * room / longest)
            tags = rf"\an5\pos({W // 2},{y})" + (rf"\fs{size}" if size != style.caption_size else "")
            if len(texts) == 1:
                body = f"{{{tags}{ANIMATION[style.caption_animation]}}}{texts[0]}"
            else:
                parts = []
                for i, t in enumerate(texts):
                    if i >= spoken and style.caption_highlight:
                        parts.append(t)  # the phrase is up as a whole, the colour shows where the voice is
                    elif i >= spoken:
                        parts.append(rf"{{\alpha&HFF&}}{t}{{\r}}")  # keeps its place, so nothing jumps when it appears
                    elif i == spoken - 1:
                        col = rf"\1c{ass_color(style.caption_highlight)}&" if style.caption_highlight else ""
                        anim = ANIMATION[style.caption_animation] if style.caption_animation != "fade" else ""
                        parts.append(f"{{{col}{anim}}}{t}{{\\r}}" if col or anim else t)
                    else:
                        parts.append(t)
                body = f"{{{tags}}}" + " ".join(parts)
                if size != style.caption_size:
                    body = body.replace(r"{\r}", rf"{{\r\fs{size}}}")
            ev.append(f"Dialogue: 1,{cs(f0, style.fps)},{cs(f1, style.fps)},Word,,0,0,0,,{body}")
    return "\n".join([*head, *ev, ""])
