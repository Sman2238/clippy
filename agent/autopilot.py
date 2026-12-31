"""Autonomous videos: starting them, several at once, and on a schedule."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, func, select

from agent import memory, service, story_service
from agent.service import UserError, notify
from config.settings import get_settings
from database.models import ACTIVE, Job, Schedule, Video, new_id
from database.session import session_scope
from tools import visuals, voice
from tools.story_specs import DEFAULT_SECONDS, GENRES, Brief, StoryPlan, StoryStyle

log = logging.getLogger(__name__)
MAX_AT_ONCE = 10
LATE = timedelta(hours=3)  # a slot missed by more than this (server was off) is skipped, not caught up
# Defaults for videos the agent invents, below anything the user asked for or saved.
LOOK = {"caption_words": 1, "caption_size": 108, "music_build": True}
GENRE_STYLE = {"scary": {"shot_seconds": 1.3, "voice_speed": 1.0}, "mystery": {"shot_seconds": 1.3, "voice_speed": 1.05}, "facts": {"shot_seconds": 1.5},
               "funny": {"shot_seconds": 1.1}, "custom": {"shot_seconds": 1.3}, "roblox": {"shot_seconds": 1.1}, "minecraft": {"shot_seconds": 1.1}}


def pictures_possible(owner: str, brief: Brief) -> str | None:
    """None if at least one source might have pictures; otherwise what is missing."""
    why = visuals.problems()
    game = visuals.game_of(brief.genre, brief.topic)
    order = [o for o in get_settings().visual_sources if not brief.visuals or o in brief.visuals]
    if "scenes" in order and "scenes" not in why:
        return None
    if "generated" in order and "generated" not in why:
        return None
    if "stock" in order and "stock" not in why and (not game or "stock" in (brief.visuals or [])):
        return None
    if "library" in order:
        with session_scope() as s:
            mine = list(s.scalars(select(Video).where(Video.owner == owner, ~Video.deleted, ~Video.source.like("stock:%"), ~Video.source.like("scenes:%"))))
        if any(visuals.fits(v.card, v.name, game) for v in mine) or any(visuals.fits({"folder": g} if g else None, p.name, game) for p, g in visuals.library_files()):
            return None
        why["library"] = f"your library has no {game.title() + ' ' if game else ''}gameplay"
    if game and "stock" not in why:
        why["stock"] = f"stock libraries have no {game.title()} gameplay"
    return "; ".join(why[o] for o in order if o in why) or "no picture source is switched on"


def style_for(owner: str, genre: str, changes: dict[str, Any]) -> StoryStyle:
    return story_service.style_for(owner, LOOK | GENRE_STYLE[genre] | memory.story_preferences(owner) | {k: v for k, v in changes.items() if v is not None})


def create(owner: str, platform: str, chat_id: str, *, genre: str = "custom", topic: str = "", seconds: int = DEFAULT_SECONDS, count: int = 1, visual_sources: list[str] | None = None,
           changes: dict[str, Any] | None = None, instructions: str = "") -> list[Job]:
    s = get_settings()
    if not s.anthropic_api_key:
        raise UserError("Writing stories needs ANTHROPIC_API_KEY in the server's .env file.")
    if not 1 <= count <= MAX_AT_ONCE:
        raise UserError(f"I can start 1 to {MAX_AT_ONCE} videos at once.")
    brief = Brief(genre=genre, topic=topic.strip(), seconds=seconds, visuals=visual_sources)
    style = style_for(owner, genre, changes or {})
    voice.resolve(style.voice_provider, style.voice)
    if missing := pictures_possible(owner, brief):
        raise UserError(f"I have nothing to show in this video yet: {missing}. Send me gameplay you recorded, put files into {s.library}, or set up one of these sources.")
    with session_scope() as db:
        active = db.scalar(select(func.count()).select_from(Job).where(Job.owner == owner, Job.status.in_(ACTIVE)))
    if active + count > max(s.max_active_jobs_per_user, count if not active else 0):
        raise UserError(f"You have {active} active jobs; {count} more would exceed the limit of {s.max_active_jobs_per_user}.")
    jobs = []
    for _ in range(count):
        plan = StoryPlan(videos=[], brief=brief.model_copy(update={"nonce": new_id()}), style=style)
        jobs.append(service.start_job(owner, platform, chat_id, "story", f"{genre} story", None, {"story": plan.model_dump()}, instructions, limit=max(count, s.max_active_jobs_per_user))[0])
    return jobs


# ---------------------------------------------------------------- schedule

def schedule(owner: str, platform: str, chat_id: str, *, per_day: int, genres: list[str], seconds: int = DEFAULT_SECONDS, topic: str = "", first_hour: int = 9, last_hour: int = 20,
             timezone: str = "UTC") -> Schedule:
    """Replaces the owner's current schedule."""
    if not 1 <= per_day <= MAX_AT_ONCE:
        raise UserError(f"I can make 1 to {MAX_AT_ONCE} videos a day.")
    if not genres or set(genres) - set(GENRES):
        raise UserError(f"Choose from these categories: {', '.join(GENRES)}.")
    if not 0 <= first_hour <= last_hour <= 23:
        raise UserError("The hours must lie between 0 and 23, the first before the last.")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise UserError(f"I don't know the time zone {timezone!r}. Use a name like Europe/Zurich.") from None
    Brief(seconds=seconds, topic=topic)
    with session_scope() as s:
        s.execute(delete(Schedule).where(Schedule.owner == owner))
        x = Schedule(owner=owner, platform=platform, chat_id=str(chat_id), per_day=per_day, genres=genres, topic=topic, seconds=seconds, first_hour=first_hour, last_hour=last_hour,
                     timezone=timezone, last_slot=datetime.now(UTC))
        s.add(x)
        return x


def current(owner: str) -> Schedule | None:
    with session_scope() as s:
        return s.scalar(select(Schedule).where(Schedule.owner == owner))


def pause(owner: str, active: bool = False) -> Schedule:
    with session_scope() as s:
        x = s.scalar(select(Schedule).where(Schedule.owner == owner))
        if not x:
            raise UserError("There is no schedule.")
        x.active, x.last_slot = active, datetime.now(UTC)
        return x


def slots(x: Schedule, day: datetime) -> list[datetime]:
    """Today's start times in UTC, spread evenly over the chosen hours."""
    zone = ZoneInfo(x.timezone)
    d = day.astimezone(zone).date()
    span = (x.last_hour - x.first_hour) * 60
    step = span / (x.per_day - 1) if x.per_day > 1 else 0
    base = datetime(d.year, d.month, d.day, x.first_hour, tzinfo=zone)
    return [(base + timedelta(minutes=round(i * step))).astimezone(UTC) for i in range(x.per_day)]


def describe(x: Schedule) -> str:
    now = datetime.now(UTC)
    ahead = [t for d in (0, 1) for t in slots(x, now + timedelta(days=d)) if t > now]
    nxt = f"Next: {ahead[0].astimezone(ZoneInfo(x.timezone)):%a %H:%M} {x.timezone}." if ahead and x.active else "It is paused."
    return (f"{x.per_day} video{'s' if x.per_day != 1 else ''} a day, {x.seconds} s, {', '.join(x.genres)}" + (f", about: {x.topic}" if x.topic else "")
            + f". {nxt} Made so far: {x.made}. Videos are only sent here, never posted anywhere.")


def tick(now: datetime | None = None) -> list[str]:
    """Called every minute by the worker. Every slot starts one video, once, even with several workers or after a restart."""
    now = now or datetime.now(UTC)
    started = []
    with session_scope() as s:
        due = list(s.scalars(select(Schedule.id).where(Schedule.active)))
    for sid in due:
        with session_scope() as s:
            x = s.scalar(select(Schedule).where(Schedule.id == sid, Schedule.active).with_for_update(skip_locked=True))
            if not x:
                continue
            open_ = [t for d in (-1, 0) for t in slots(x, now + timedelta(days=d)) if t <= now and (x.last_slot is None or t > x.last_slot)]
            if not open_:
                continue
            slot = open_[-1]
            x.last_slot = slot  # claimed before the work starts, so it cannot start twice
            if now - slot > LATE:
                continue
            x.made += 1
            number = x.made
        genre = x.genres[(number - 1) % len(x.genres)]
        try:
            started.append(create(x.owner, x.platform, x.chat_id, genre=genre, topic=x.topic, seconds=x.seconds, instructions="scheduled")[0].id)
        except (UserError, ValueError, voice.VoiceError, FileNotFoundError) as e:
            log.warning("schedule %s: %s", sid, e)
            notify(x.platform, x.chat_id, f"The scheduled video could not start: {e}", dedupe_key=f"schedule:{sid}:{slot.isoformat()}")
    return started
