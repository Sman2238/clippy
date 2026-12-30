"""Animated captions as an ASS script, burned in by libass."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from tools.specs import OUTPUT_SIZE, RenderStyle, Word


@dataclass(frozen=True)
class Theme:
    font: str
    size: int  # at 1080 px on the short side
    color: str
    active: str
    outline: str = "#000000"
    outline_w: float = 7
    shadow: float = 2
    upper: bool = False
    max_words: int = 4
    max_chars: int = 20
    pop: bool = False          # active word springs up
    boxed: bool = False        # active word sits on a coloured block
    fill: bool = False         # words stay coloured once spoken


THEMES: dict[str, Theme] = {
    "bold": Theme("Anton", 104, "#FFFFFF", "#FFD400", upper=True, max_words=3, max_chars=16, pop=True),
    "karaoke": Theme("Poppins ExtraBold", 76, "#FFFFFF", "#33E17A", max_words=6, max_chars=30, fill=True),
    "box": Theme("Poppins ExtraBold", 80, "#FFFFFF", "#7A3CFF", max_words=4, max_chars=20, boxed=True),
    "comic": Theme("Bangers", 112, "#FFFFFF", "#FF4D4D", outline_w=9, upper=True, max_words=3, max_chars=16, pop=True),
    "minimal": Theme("Poppins ExtraBold", 58, "#FFFFFF", "#FFFFFF", outline_w=3, max_words=7, max_chars=34),
}


def ass_color(hex_: str, alpha: int = 0) -> str:
    r, g, b = hex_[1:3], hex_[3:5], hex_[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def ass_time(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def escape(text: str) -> str:
    """Neutralise ASS override syntax so transcript or watermark text can never inject styling."""
    return re.sub(r"\s+", " ", text.replace("\\", "/").replace("{", "(").replace("}", ")")).strip()


def group_words(words: list[Word], theme: Theme) -> list[list[Word]]:
    groups: list[list[Word]] = []
    for w in words:
        g = groups[-1] if groups else None
        if (g and len(g) < theme.max_words and sum(len(x.text) + 1 for x in g) + len(w.text) <= theme.max_chars
                and w.start - g[-1].end < 0.6 and not re.search(r"[.!?…]$", g[-1].text) and g[-1].speaker == w.speaker):
            g.append(w)
        else:
            groups.append([w])
    return groups


def build_ass(words: list[Word], duration: float, style: RenderStyle) -> str:
    """words are clip-relative."""
    W, H = OUTPUT_SIZE[style.aspect]
    th = THEMES.get(style.captions)
    active = style.highlight_color or (th.active if th else "#FFD400")
    # Vertical video: keep clear of the platform UI that covers the bottom fifth of the screen.
    margin_v = {"9:16": {"bottom": 480, "top": 260}, "1:1": {"bottom": 90, "top": 90}, "16:9": {"bottom": 80, "top": 80}}[
        style.aspect].get(style.caption_position, 0)
    align = {"bottom": 2, "middle": 5, "top": 8}[style.caption_position]
    size = th.size if th else 60
    size = int(size * (0.8 if style.aspect != "9:16" else 1))
    margin_h = int(W * (0.07 if style.aspect == "9:16" else 0.12))
    styles = [
        f"Style: Cap,{th.font if th else 'Poppins ExtraBold'},{size},{ass_color(th.color if th else '#FFFFFF')},&H000000FF,"
        f"{ass_color(th.outline if th else '#000000')},&H80000000,0,0,0,0,100,100,0,0,1,{th.outline_w if th else 3},"
        f"{th.shadow if th else 0},{align},{margin_h},{margin_h},{margin_v},1",
        f"Style: Mark,Poppins ExtraBold,34,{ass_color('#FFFFFF', 0x50)},&H000000FF,{ass_color('#000000', 0x90)},&HFF000000,"
        "0,0,0,0,100,100,0,0,1,2,0,7,48,48,64,1",
    ]
    events: list[str] = []
    if style.watermark:
        events.append(f"Dialogue: 5,{ass_time(0)},{ass_time(duration)},Mark,,0,0,0,,{escape(style.watermark)}")
    if th:
        groups = group_words([w for w in words if escape(w.text)], th)
        for gi, g in enumerate(groups):
            g_end = min(duration, g[-1].end + 0.25)
            if gi + 1 < len(groups):
                g_end = min(g_end, groups[gi + 1][0].start)
            texts = [escape(w.text).upper() if th.upper else escape(w.text) for w in g]
            for i, w in enumerate(g):
                t0 = max(0.0, w.start)
                t1 = g[i + 1].start if i + 1 < len(g) else g_end
                if round(t1 * 100) <= round(t0 * 100):
                    continue
                parts = []
                for j, text in enumerate(texts):
                    if j == i and th.boxed:
                        c = ass_color(active)
                        parts.append(f"{{\\3c{c}&\\4a&HFF&\\bord12}}{text}{{\\r}}")
                    elif j == i or (th.fill and j < i):
                        pop = "\\fscx86\\fscy86\\t(0,90,\\fscx100\\fscy100)" if th.pop and j == i else ""
                        parts.append(f"{{\\1c{ass_color(active)}&{pop}}}{text}{{\\r}}")
                    else:
                        parts.append(text)
                events.append(f"Dialogue: 1,{ass_time(t0)},{ass_time(t1)},Cap,,0,0,0,,{' '.join(parts)}")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,"
        "ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        *styles, "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text", *events, ""])


def caption_text(ass: str) -> str:
    """Recover the words that are actually on screen, for checking against the audio."""
    out, last = [], None
    for line in ass.splitlines():
        if line.startswith("Dialogue: 1,"):
            text = re.sub(r"\{[^}]*\}", "", line.split(",", 9)[9])
            if text != last:
                out.append(text)
            last = text
    return " ".join(out)


def write_ass(path: Path, words: list[Word], duration: float, style: RenderStyle) -> str:
    text = build_ass(words, duration, style)
    path.write_text(text, encoding="utf-8")
    return text
