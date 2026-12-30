"""Story operations shared by the agent's tools, the bots and the worker: narrations, footage choice, starting and changing stories."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select

from agent import memory, service
from agent.service import UserError
from config.settings import get_settings
from database.models import Clip, Job, Narration, Video
from database.session import session_scope
from tools import sound, story_captions, voice
from tools.ffmpeg import MediaError
from tools.files import resolve_media, sha256
from tools.narration import AUDIO_EXT, probe_audio
from tools.story_specs import NULLABLE, StoryPlan, StoryStyle

RECENT = timedelta(hours=24)


# ---------------------------------------------------------------- narrations

def register_narration(owner: str, path: Path, name: str, kind: str = "recorded", script: str | None = None, tts: tuple[str, str, str] | None = None) -> Narration:
    """kind: recorded | generated. tts = (cache key, provider, voice)"""
    seconds = probe_audio(path)
    limit = get_settings().max_narration_minutes
    if seconds > limit * 60:
        raise MediaError(f"The narration is {seconds / 60:.1f} minutes long; the limit is {limit:g}.")
    if seconds < 1.5:
        raise MediaError("That recording is too short to be a narration.")
    digest = sha256(path)
    with session_scope() as s:
        n = s.scalar(select(Narration).where(Narration.owner == owner, Narration.sha256 == digest))
        if n:
            if not Path(n.path).exists():
                n.path = str(path)
            n.created_at = datetime.now(UTC)
            return n
        n = Narration(owner=owner, name=name[:300], path=str(path), sha256=digest, duration=seconds, kind=kind, script=script,
                      tts_key=tts[0] if tts else None, provider=tts[1] if tts else None, voice=tts[2] if tts else None)
        s.add(n)
        return n


def get_narration(owner: str, ref: str) -> Narration:
    """'latest', an id, a name, or an audio file in the server's upload folders."""
    with session_scope() as s:
        q = select(Narration).where(Narration.owner == owner).order_by(Narration.created_at.desc())
        if ref.lower() in ("", "latest", "last"):
            n = s.scalar(q.where(Narration.kind == "recorded").limit(1))
        else:
            n = s.scalar(q.where(or_(Narration.id == ref, Narration.name == ref)).limit(1))
    if n:
        return n
    if ref.lower() in ("", "latest", "last"):
        raise UserError("There is no narration yet. Send me a voice message or audio file, or give me a script to read out.")
    path = resolve_media(ref)
    if path.suffix.lower() not in AUDIO_EXT:
        raise UserError(f"{ref} is not an audio file.")
    return register_narration(owner, path, path.name)


def _last_story(owner: str) -> Job | None:
    with session_scope() as s:
        return s.scalar(select(Job).where(Job.owner == owner, Job.kind == "story").order_by(Job.created_at.desc()).limit(1))


def waiting_narration(owner: str) -> Narration | None:
    """A recording that arrived recently and has not been used."""
    last = _last_story(owner)
    with session_scope() as s:
        q = select(Narration).where(Narration.owner == owner, Narration.kind == "recorded", Narration.created_at > datetime.now(UTC) - RECENT)
        if last:
            q = q.where(Narration.created_at > last.created_at)
        return s.scalar(q.order_by(Narration.created_at.desc()).limit(1))


def waiting_footage(owner: str) -> list[Video]:
    """Videos that arrived since the last story and were not used for clips: oldest first."""
    last = _last_story(owner)
    with session_scope() as s:
        q = select(Video).where(Video.owner == owner, ~Video.deleted, ~Video.source.like("generated:%"), ~Video.source.like("stock:%"), ~Video.source.like("scenes:%"), Video.source != "library", Video.created_at > datetime.now(UTC) - RECENT,
                                ~select(Job.id).where(Job.video_id == Video.id, Job.kind != "story").exists())
        if last:
            q = q.where(Video.created_at > last.created_at)
        return list(s.scalars(q.order_by(Video.created_at).limit(40)))


# ---------------------------------------------------------------- styles

def style_for(owner: str, changes: dict[str, Any], base: StoryStyle | None = None) -> StoryStyle:
    """defaults <- remembered story preferences <- what was asked for this time. With `base`, only the changes apply."""
    data = base.model_dump() if base else memory.story_preferences(owner)
    data |= {k: v for k, v in changes.items() if v is not None}
    data = {k: None if k in NULLABLE and str(v).lower() in ("none", "off", "default") else v for k, v in data.items()}
    st = StoryStyle.model_validate(data)
    st.caption_font = story_captions.font_file(st.caption_font)[0]
    if st.music:
        sound.check(st.music)
    return st


# ---------------------------------------------------------------- jobs

def verbatim(script: str, message: str) -> str:
    """Models paraphrase long texts. When the script came from the user's message, take the user's own words."""
    key = lambda t: re.sub(r"\W", "", t.lower())  # noqa: E731
    sw, spans = [k for t in script.split() if (k := key(t))], [(m, k) for m in re.finditer(r"\S+", message) if (k := key(m[0]))]
    keys = [k for _, k in spans]
    n = min(4, len(sw))
    if len(sw) < 6:
        return script
    a = next((i for i in range(len(keys)) if keys[i: i + n] == sw[:n]), None)
    b = next((i for i in range(len(keys) - n, -1, -1) if keys[i: i + n] == sw[-n:]), None)
    if a is None or b is None or b < a or not 0.7 < (b + n - a) / len(sw) < 1.4:
        return script
    return message[spans[a][0].start(): spans[b + n - 1][0].end()]


def create_story(owner: str, platform: str, chat_id: str, *, videos: list[str] | None = None, narration: str | None = None, script: str | None = None,
                 changes: dict[str, Any] | None = None, wishes: str = "", instructions: str = "") -> tuple[Job, bool]:
    style = style_for(owner, changes or {})
    if script and script.strip():
        script = script.strip()
        if not re.search(r"\w", script):
            raise UserError("The script has no words to speak.")
        if len(script) > get_settings().max_narration_minutes * 1000:  # about 150 words a minute
            raise UserError(f"That script would run longer than {get_settings().max_narration_minutes:g} minutes. Please shorten it.")
    if narration or not script:
        n = get_narration(owner, narration or "latest").id
    else:
        n = None
        voice.resolve(style.voice_provider, style.voice)  # missing keys or models are reported now, not in ten minutes
    if videos:
        refs = [service.resolve_ref(owner, v)[0] for v in videos]
    else:
        refs = [v.id for v in waiting_footage(owner)]
        if not refs and (last := _last_story(owner)):
            refs = last.plan["story"]["videos"]
        if not refs:
            raise UserError("I have no gameplay footage for this. Send me one or more gameplay videos first.")
    plan = StoryPlan(videos=list(dict.fromkeys(refs)), narration=n, script=script or None, style=style, wishes=wishes[:1000])
    return _start(owner, platform, chat_id, plan, instructions)


def _start(owner: str, platform: str, chat_id: str, plan: StoryPlan, instructions: str) -> tuple[Job, bool]:
    with session_scope() as s:
        first = s.scalar(select(Video.id).where(Video.owner == owner, Video.id == plan.videos[0]))
    return service.start_job(owner, platform, chat_id, "story", ", ".join(plan.videos), first, {"story": plan.model_dump()}, instructions)


def get_story(owner: str, ref: str = "latest") -> Clip:
    """A finished story version by clip id, job id or 'latest'."""
    with session_scope() as s:
        q = select(Clip).join(Job).where(Job.owner == owner, Job.kind == "story", Clip.path.is_not(None)).order_by(Clip.created_at.desc())
        c = s.scalar(q.limit(1) if ref.lower() in ("", "latest", "last") else q.where(or_(Clip.id == ref, Clip.job_id == ref)).limit(1))
    if not c:
        raise UserError("There is no finished story yet." if ref.lower() in ("", "latest", "last") else f"No story {ref}.")
    return c


def edit_story(owner: str, platform: str, chat_id: str, ref: str = "latest", *, changes: dict[str, Any] | None = None, replace_shots: list[int] | None = None,
               add_videos: list[str] | None = None, narration: str | None = None, script: str | None = None, reshuffle: bool = False, respeak: list[int] | None = None, wishes: str = "",
               instructions: str = "") -> tuple[Job, bool]:
    """A new version of a finished story. With nothing to change it is rendered again exactly as it was."""
    clip = get_story(owner, ref)
    old = clip.spec["story"]
    style = style_for(owner, changes or {}, StoryStyle.model_validate(old["style"]))
    bad = [n for n in replace_shots or [] if not 1 <= n <= len(old["shots"])]
    if bad:
        raise UserError(f"That video has shots 1 to {len(old['shots'])}; there is no shot {bad[0]}.")
    tale = old.get("tale")
    if respeak and not tale:
        raise UserError("Single sentences can be recorded again only in stories I wrote. For this one, send a new recording or script.")
    bad = [n for n in respeak or [] if not 1 <= n <= len(tale["sentences"])]
    if bad:
        raise UserError(f"That story has sentences 1 to {len(tale['sentences'])}; there is no sentence {bad[0]}.")
    was = StoryStyle.model_validate(old["style"])
    how = lambda x: (x.voice_provider, x.voice, x.voice_speed, x.voice_energy)  # noqa: E731
    new_voice = how(style) != how(was) or bool(respeak)
    words, text = narration, script
    if not narration and not script:
        words, text = (None, old["script"]) if new_voice and old["generated"] else (old["narration"], old["script"])
    elif narration:
        words = get_narration(owner, narration).id
    if text and not words:
        voice.resolve(style.voice_provider, style.voice)
    videos = [*old["videos"], *(service.resolve_ref(owner, v)[0] for v in add_videos or [])]
    plan = StoryPlan(videos=list(dict.fromkeys(videos)), narration=words, script=text, style=style, seed=old["seed"] + bool(reshuffle), base_clip=clip.id,
                     replace_shots=sorted(set(replace_shots or [])), respeak=sorted(set(respeak or [])), wishes=wishes or old.get("wishes", ""))
    return _start(owner, platform, chat_id, plan, instructions)


def summary(clip: Clip, shots: bool = False) -> dict:
    sp = clip.spec["story"]
    fps = sp["style"]["fps"]
    out = {"story": clip.id, "job": clip.job_id, "title": clip.title, "seconds": round(clip.end - clip.start, 1), "score": clip.score, "settings": sp["style"],
           "videos": sp["videos"], "made": clip.created_at.strftime("%Y-%m-%d %H:%M")}
    if tale := sp.get("tale"):
        out |= {"written_by_me": True, "genre": tale["genre"], "topic": tale["topic"], "fictional": tale["fictional"], "marks": (clip.quality or {}).get("scorecard", {}).get("marks")}
    if shots:
        out["shots"] = [{"shot": i + 1, "at": round(x["f0"] / fps, 1), "shows": x["what"], "source": f"{x['video']} {x['src']:.0f}s"} for i, x in enumerate(sp["shots"])]
        out["quality"] = clip.quality
        if tale:
            out["sentences"] = [{"sentence": i + 1, "text": x["text"], "delivery": x["delivery"]} for i, x in enumerate(tale["sentences"])]
    return out


def list_stories(owner: str, limit: int = 10) -> list[Clip]:
    with session_scope() as s:
        return list(s.scalars(select(Clip).join(Job).where(Job.owner == owner, Job.kind == "story", Clip.path.is_not(None)).order_by(Clip.created_at.desc()).limit(limit)))


def library(owner: str) -> dict:
    """What footage there is, by game."""
    from tools import visuals

    with session_scope() as s:
        mine = list(s.scalars(select(Video).where(Video.owner == owner, ~Video.deleted).order_by(Video.created_at.desc()).limit(200)))
        known = {v.path for v in mine}
    out: dict[str, list] = {}
    for v in mine:
        c = v.card or {}
        if v.source.startswith(("stock:", "scenes:")) or (c.get("gameplay") is False):
            continue
        out.setdefault(c.get("game") or c.get("folder") or "not looked at yet", []).append(
            {"video": v.id, "name": v.name, "minutes": round(v.duration / 60, 1), "generated": v.source.startswith("generated:")} | {k: c[k] for k in ("environment", "activities", "look") if c.get(k)})
    new = [f"{g or '?'}/{p.name}" for p, g in visuals.library_files() if str(p) not in known]
    why = visuals.problems()
    return {"footage": out, "new_files_in_library_folder": new[:50], "sources": {o: why.get(o, "ready") for o in get_settings().visual_sources}}


def touch_video(video_id: str) -> None:
    """Sending a known video again makes it the latest one."""
    with session_scope() as s:
        if v := s.get(Video, video_id):
            v.created_at = func.now()
