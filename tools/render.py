"""The FFmpeg rendering engine: audio stage, then one video pass that builds the final file."""
from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from config.resources import detect
from config.settings import get_settings
from tools.captions import write_ass
from tools.ffmpeg import MediaInfo, run
from tools.files import resolve_asset
from tools.specs import OUTPUT_SIZE, FramingPlan, RenderStyle, Word

TARGET_LUFS = -14.0
MAX_FPS = 30.0
Check = Callable[[], bool] | None


@dataclass(frozen=True)
class RenderRequest:
    source: Path
    info: MediaInfo
    start: float
    duration: float
    style: RenderStyle
    framing: FramingPlan
    words: list[Word]  # clip-relative
    workdir: Path
    output: Path


# ---------------------------------------------------------------- audio

def measure_loudness(path: Path, cancelled: Check = None) -> dict:
    log = run(["-i", str(path), "-af", f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], cancelled=cancelled)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", log)
    if not m:
        raise RuntimeError("loudness measurement produced no result")
    return json.loads(m.group(0))


def build_audio(r: RenderRequest, cancelled: Check = None) -> Path:
    s, d = r.style, r.duration
    mix, out = r.workdir / "mix.wav", r.workdir / "audio.wav"
    args = ["-v", "error"]
    if r.info.has_audio:
        args += ["-ss", f"{r.start:.3f}", "-t", f"{d:.3f}", "-i", str(r.source)]
    else:
        args += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    edge = min(0.04, d / 10)  # tiny fades: no clicks at the cut points
    voice = (f"[0:a:0]aresample=48000:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=0:{d:.3f},"
             f"afade=t=in:d={edge:.3f},afade=t=out:st={d - edge:.3f}:d={edge:.3f}")
    if s.music:
        args += ["-stream_loop", "-1", "-i", str(resolve_asset("music", s.music))]
        fade = min(1.5, d / 4)
        graph = (f"{voice},asplit[v][key];"
                 f"[1:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=0:{d:.3f},volume={s.music_volume:.3f},"
                 f"afade=t=out:st={d - fade:.3f}:d={fade:.3f}[m];"
                 "[m][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck];"
                 "[v][duck]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        graph = f"{voice}[a]"
    run([*args, "-filter_complex", graph, "-map", "[a]", "-c:a", "pcm_f32le", str(mix)], cancelled=cancelled)
    if not s.normalize_audio:
        return mix
    return master(mix, out, cancelled)


def master(mix: Path, out: Path, cancelled: Check = None, limit: bool = False) -> Path:
    """Two-pass loudness normalisation; `limit` first tames peaks that would keep it from reaching the target. Leaves near-silence alone and returns the file to use."""
    m = measure_loudness(mix, cancelled)
    try:
        silent = float(m["input_i"]) < -60
    except ValueError:
        silent = True
    if silent:  # amplifying silence only produces noise
        run(["-v", "error", "-i", str(mix), "-c:a", "pcm_s16le", str(out)], cancelled=cancelled)
        return out
    top = -2.2 if limit else -1.5  # AAC can add more than 1 dB to a single peak
    if limit and float(m["input_tp"]) - float(m["input_i"]) > 10.8:
        tamed = mix.with_suffix(".limited.wav")
        ceiling = min(1.0, max(0.0625, 10 ** ((float(m["input_i"]) + 10.3) / 20)))
        run(["-v", "error", "-i", str(mix), "-af", f"aresample=192000,alimiter=limit={ceiling:.4f}:attack=3:release=70:level=false,aresample=48000", "-c:a", "pcm_f32le", str(tamed)],
            cancelled=cancelled)
        tamed.replace(mix)
        m = measure_loudness(mix, cancelled)
    run(["-v", "error", "-i", str(mix), "-af",
         f"loudnorm=I={TARGET_LUFS}:TP={top}:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
         f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000",
         "-c:a", "pcm_s16le", str(out)], cancelled=cancelled)
    mix.unlink()
    return out


# ---------------------------------------------------------------- video

def crop_commands(plan: FramingPlan, duration: float, fps: float) -> str:
    """sendcmd script. Neighbouring samples are interpolated per frame; large jumps are kept as hard cuts."""
    lines, path = [], plan.path
    for i, k in enumerate(path):
        lines.append(f"{k.t:.3f} crop x {k.x}, crop y {k.y};")
        if i + 1 < len(path):
            nxt = path[i + 1]
            gap, dx = nxt.t - k.t, nxt.x - k.x
            if gap <= 0.2 and abs(dx) < plan.crop_w * 0.15:
                steps = int(gap * fps)
                lines += [f"{k.t + gap * j / steps:.3f} crop x {round(k.x + dx * j / steps)};" for j in range(1, steps)]
    return "\n".join(lines) + "\n"


def encoder_args(encoder: str, duration: float, threads: int) -> list[str]:
    """Quality-targeted, with a ceiling that keeps the file inside the chat platform's upload limit when it can."""
    budget = get_settings().telegram_max_upload_mb * 8000 * 0.93 / max(duration, 1) - 160
    maxrate = int(min(12000, max(2500, budget)))
    cap = ["-maxrate", f"{maxrate}k", "-bufsize", f"{maxrate * 2}k"]
    return {
        "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0", *cap],
        "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "21", *cap],
        "h264_vaapi": ["-c:v", "h264_vaapi", "-b:v", f"{int(maxrate * 0.8)}k", *cap],
        "libx264": ["-c:v", "libx264", "-preset", "veryfast" if threads < 6 else "medium", "-crf", "20", *cap, "-threads", str(threads)],
    }[encoder]


def video_graph(r: RenderRequest, fps: float, logo_input: int | None, encoder: str) -> str:
    W, H = OUTPUT_SIZE[r.style.aspect]
    f, s = r.framing, r.style
    head = f"[0:v:0]setpts=PTS-STARTPTS,fps={fps:g},"
    if f.mode == "crop":
        k = f.path[0]
        dynamic = "sendcmd=f=crop.cmd," if len(f.path) > 1 else ""
        g = [f"{head}{dynamic}crop={f.crop_w}:{f.crop_h}:{k.x}:{k.y},scale={W}:{H}:flags=lanczos,setsar=1[base]"]
    elif f.mode == "blur":
        # blur a quarter-size copy: same look, a fraction of the CPU time
        bw, bh = W // 4 // 2 * 2, H // 4 // 2 * 2
        g = [f"{head}split[a][b]",
             f"[a]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},gblur=sigma=12,eq=brightness=-0.12:saturation=1.15,"
             f"scale={W}:{H},setsar=1[bg]",
             f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1[fg]",
             "[bg][fg]overlay=(W-w)/2:(H-h)/2[base]"]
    else:
        g = [f"{head}scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
             f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x{s.background_color[1:]},setsar=1[base]"]
    last = "base"
    if s.captions != "none" or s.watermark:
        g.append(f"[{last}]ass=captions.ass:fontsdir=fonts[cap]")
        last = "cap"
    if logo_input is not None:
        g.append(f"[{logo_input}:v]scale={int(W * 0.15)}:-1,format=rgba,colorchannelmixer=aa=0.9[logo]")
        g.append(f"[{last}][logo]overlay=W-w-48:56[lg]")
        last = "lg"
    if s.progress_bar:
        color = (s.highlight_color or "#FFD400")[1:]
        g.append(f"color=c=0x{color}:s={W}x12:r={fps:g}[bar]")
        g.append(f"[{last}][bar]overlay=x='-w+w*t/{r.duration:.3f}':y=H-h:shortest=1[pb]")
        last = "pb"
    g.append(f"[{last}]{'format=nv12,hwupload' if encoder == 'h264_vaapi' else 'format=yuv420p'}[vout]")
    return ";".join(g)


def render(r: RenderRequest, progress: Callable[[float], None] | None = None, cancelled: Check = None) -> str:
    """Produce r.output. Returns the caption script that was burned in."""
    r.workdir.mkdir(parents=True, exist_ok=True)
    audio = build_audio(r, cancelled)
    ass = write_ass(r.workdir / "captions.ass", r.words, r.duration, r.style)
    fonts = r.workdir / "fonts"
    if not fonts.exists():
        shutil.copytree(get_settings().assets_dir / "fonts", fonts)
    fps = round(min(MAX_FPS, r.info.fps), 3)
    if r.framing.mode == "crop" and len(r.framing.path) > 1:
        (r.workdir / "crop.cmd").write_text(crop_commands(r.framing, r.duration, fps))
    res = detect()
    encoder = res.video_encoder

    def attempt(enc: str) -> None:
        args = ["-v", "error"]
        if enc == "h264_vaapi":
            args += ["-vaapi_device", "/dev/dri/renderD128"]
        args += ["-ss", f"{r.start:.3f}", "-t", f"{r.duration:.3f}", "-i", str(r.source), "-i", audio.name]
        logo = None
        if r.style.logo:
            args += ["-i", str(resolve_asset("logos", r.style.logo))]
            logo = 2
        tmp = r.workdir / "out.mp4"
        # paths inside the filter graph are fixed relative names, so user-controlled names never need escaping
        run([*args, "-filter_complex", video_graph(r, fps, logo, enc), "-map", "[vout]", "-map", "1:a:0",
             *encoder_args(enc, r.duration, res.threads_per_job), "-c:a", "aac", "-b:a", "160k", "-t", f"{r.duration:.3f}",
             "-movflags", "+faststart", "-map_metadata", "-1", "out.mp4"],
            duration=r.duration, progress=progress, cancelled=cancelled, cwd=r.workdir)
        r.output.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp, r.output)

    try:
        attempt(encoder)
    except RuntimeError as e:
        from tools.ffmpeg import Cancelled

        if encoder == "libx264" or isinstance(e, Cancelled):
            raise
        attempt("libx264")  # a busy or missing GPU must not fail the clip
    audio.unlink(missing_ok=True)
    return ass
