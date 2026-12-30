"""Everything both chat platforms share. The adapters only translate between their SDK and this module."""
from __future__ import annotations

import asyncio
import logging
import os
import socket
from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select, update
from sqlalchemy.orm import selectinload

from agent import brain, memory, service
from agent.llm import LLMError
from config.settings import get_settings
from database.models import ACTIVE, Clip, Job, Notification
from database.session import session_scope
from tools import registry
from tools.ffmpeg import MediaError
from tools.files import AccessDenied, list_media

log = logging.getLogger(__name__)
MAX_DELIVERY_ATTEMPTS = 8

COMMANDS = {
    "start": "Introduction",
    "help": "What I can do",
    "status": "Progress of active jobs",
    "upload": "How to get videos to me",
    "jobs": "Recent jobs",
    "clips": "Finished clips",
    "settings": "Show or change defaults",
    "memory": "Show, add or delete what I remember",
    "cancel": "Stop a job",
    "retry": "Resume a failed job",
    "usage": "AI spending",
}

HELP = """Send me a video, or tell me where it is, and say what you want. For example:

“Analyze this podcast, find the 15 best moments, 30–60 seconds, vertical, animated captions and speaker tracking.”

Other things you can say:
• “Make the captions purple boxes on clip ab12cd34ef56”
• “Start that clip 3 seconds earlier”
• “From now on always use karaoke captions and my logo”

Commands:
""" + "\n".join(f"/{k} – {v}" for k, v in COMMANDS.items())


class DeliveryError(RuntimeError):
    def __init__(self, message: str, retry_after: float | None = None, permanent: bool = False):
        super().__init__(message)
        self.retry_after, self.permanent = retry_after, permanent


class Transport(ABC):
    platform: str
    max_upload_bytes: int

    @abstractmethod
    async def send_text(self, chat_id: str, text: str) -> str: ...

    @abstractmethod
    async def edit_text(self, chat_id: str, message_id: str, text: str) -> None: ...

    @abstractmethod
    async def send_video(self, chat_id: str, path: Path, caption: str, clip: Clip) -> None: ...


# ---------------------------------------------------------------- commands and conversation

def job_line(j: Job) -> str:
    name = j.video.name if j.video else j.source_ref.rsplit("/", 1)[-1]
    done = sum(c.status == "done" for c in j.clips)
    extra = {"running": f"{j.progress:.0f}% – {j.stage}", "completed": f"{done} clips", "failed": j.error or ""}.get(j.status, "")
    return f"{j.id} · {name[:40]} · {j.status}{' · ' + extra[:120] if extra else ''}"


def upload_help() -> str:
    s = get_settings()
    text = f"""Three ways to give me a video:

1. Send it here as a video or file (up to {s.telegram_max_download_mb} MB on Telegram).
2. Send a direct https:// link to a video file you have the rights to use.
3. For big files, copy it to {s.uploads} on the server, then tell me the file name.

Then say what you want, or put the instructions in the caption."""
    files = list_media(8)
    if files:
        text += "\n\nOn the server now:\n" + "\n".join(f"• {f['path']} ({f['mb']:g} MB)" for f in files)
    return text


def settings_text(owner: str) -> str:
    p = memory.build_plan(owner, {})
    rows = [("clip_count", p.clip_count), ("min_seconds", p.min_seconds), ("max_seconds", p.max_seconds), *p.style.model_dump().items(),
            ("output_folder", memory.preferences(owner).get("output_folder"))]
    return ("Defaults for new jobs:\n" + "\n".join(f"{k} = {f'{v:g}' if isinstance(v, float) else v}" for k, v in rows)
            + "\n\nChange one with /settings <name> <value>, e.g. /settings captions karaoke\nReset one with /settings <name> reset")


def command(owner: str, name: str, args: str) -> str:
    """Slash commands work without Claude, so the bot stays controllable when the API is down or over budget."""
    words = args.split()
    if name == "start":
        return "Hi! I'm your video clipping agent. " + HELP
    if name == "help":
        return HELP
    if name == "upload":
        return upload_help()
    if name == "status":
        jobs = service.list_jobs(owner, active_only=True)
        return "\n".join(job_line(j) for j in jobs) if jobs else "Nothing is running."
    if name == "jobs":
        jobs = service.list_jobs(owner)
        return "\n".join(job_line(j) for j in jobs) if jobs else "No jobs yet. Send me a video to start."
    if name == "clips":
        clips = service.list_clips(owner, words[0] if words else None)
        return "\n".join(f"{c.id} · {c.title[:60]} · {c.end - c.start:.0f}s{f' · {c.score:g}/10' if c.score is not None else ''}{'' if c.status == 'done' else ' · held back'}"
                         for c in clips) if clips else "No clips yet."
    if name == "settings":
        if len(words) >= 2:
            key, value = words[0], " ".join(words[1:])
            if value == "reset":
                return f"{key} is back to its default." if memory.forget(owner, key) else f"{key} was already at its default."
            memory.remember(owner, "preference", key, value)
            return f"Saved: {key} = {memory.preferences(owner)[key]}"
        return settings_text(owner)
    if name == "memory":
        if len(words) >= 2 and words[0] in ("forget", "delete"):
            key = " ".join(words[1:])
            return "Forgotten." if memory.forget(owner, key) else f"I have nothing stored under “{key}”."
        if len(words) >= 3 and words[0] in ("rule", "note", "project"):
            memory.remember(owner, words[0], words[1], " ".join(words[2:]))
            return "Saved."
        items = memory.everything(owner)
        listing = "\n".join(f"[{m.kind}] {m.key}: {m.value}" for m in items) if items else "I don't remember anything yet."
        return listing + "\n\nEdit with:\n/memory rule <name> <text>\n/memory note <name> <text>\n/memory forget <name>"
    if name == "cancel":
        if words:
            return service.cancel_job(owner, words[0])
        active = service.list_jobs(owner, active_only=True)
        if len(active) == 1:
            return service.cancel_job(owner, active[0].id)
        return "Which one? /cancel <id>\n" + "\n".join(job_line(j) for j in active) if active else "Nothing is running."
    if name == "retry":
        if words:
            return service.retry_job(owner, words[0])
        failed = next((j for j in service.list_jobs(owner) if j.status in ("failed", "cancelled")), None)
        return service.retry_job(owner, failed.id) if failed else "There is no failed job to retry."
    if name == "usage":
        u = registry.usage_summary()
        return (f"Today: ${u['today_usd']:.2f} of ${u['daily_budget_usd']:.2f}\nThis month: ${u['month_usd']:.2f} in {u['month_requests']} requests "
                f"({u['month_input_tokens']:,} tokens in, {u['month_output_tokens']:,} out)\nLimit per job: ${u['job_budget_usd']:.2f}")
    if name in ("approve", "deny"):
        return registry.decide(owner, words[0] if words else "", name == "approve")
    return f"I don't know /{name}. Try /help."


class Engine:
    """Handles one platform's incoming messages, one at a time per user."""

    def __init__(self, platform: str):
        self.platform = platform
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def message(self, user_id: int | str, chat_id: int | str, text: str) -> brain.Reply:
        owner = get_settings().owner_key(self.platform, user_id)
        async with self._locks[owner]:
            return await asyncio.to_thread(self._message, owner, str(chat_id), text.strip())

    def _message(self, owner: str, chat_id: str, text: str) -> brain.Reply:
        try:
            if text.startswith("/"):
                name, _, args = text[1:].partition(" ")
                return brain.Reply(command(owner, name.split("@")[0].lower(), args.strip()))
            return brain.handle(registry.Context(owner, self.platform, chat_id, text))
        except (service.UserError, LLMError, MediaError, AccessDenied, FileNotFoundError) as e:
            return brain.Reply(str(e))
        except ValueError as e:
            from pydantic import ValidationError

            return brain.Reply(memory.explain(e) if isinstance(e, ValidationError) else str(e))
        except Exception:
            log.exception("message handling failed")
            return brain.Reply("Something went wrong on my side. The details are in the server log; commands like /status still work.")

    async def received_file(self, user_id: int | str, chat_id: int | str, path: Path, name: str, instructions: str) -> brain.Reply:
        owner = get_settings().owner_key(self.platform, user_id)
        try:
            v = await asyncio.to_thread(service.register_video, owner, path, self.platform, name)
            if Path(v.path) != path:
                path.unlink(missing_ok=True)  # the same video was already in the library
        except MediaError as e:
            path.unlink(missing_ok=True)  # not a usable video, so not an original worth keeping
            return brain.Reply(str(e))
        if instructions:
            return await self.message(user_id, chat_id, f"[I just sent the video {v.id} “{v.name}”] {instructions}")
        return brain.Reply(f"Got “{v.name}” ({v.duration / 60:.1f} min, {v.width}x{v.height}). What should I make from it? "
                           "For example: “5 vertical clips of 30–60 seconds with bold captions”.")

    async def decide(self, user_id: int | str, approval_id: str, approve: bool) -> str:
        owner = get_settings().owner_key(self.platform, user_id)
        return await asyncio.to_thread(registry.decide, owner, approval_id, approve)


# ---------------------------------------------------------------- outgoing

def status_text(j: Job) -> str:
    filled = round(j.progress / 10)
    name = j.video.name if j.video else j.source_ref.rsplit("/", 1)[-1]
    return f"{name[:60]}\n{'█' * filled}{'░' * (10 - filled)} {j.progress:.0f}%\n{j.stage}\nJob {j.id}"


class Courier:
    """Delivers the outbox and keeps one live progress message per job."""

    def __init__(self, transport: Transport):
        self.t = transport
        self._shown: dict[str, tuple[str, float]] = {}
        self._warned: set[str] = set()

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
                await asyncio.to_thread(self._alive)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("courier tick failed")
                await asyncio.sleep(5)
            await asyncio.sleep(2)

    def _alive(self) -> None:
        service.redis_client().set(f"heartbeat:{self.t.platform}", "1", ex=90)
        sd_notify("WATCHDOG=1")

    async def tick(self) -> None:
        await self.progress()
        for n, clip in await asyncio.to_thread(self._due):
            await self.deliver(n, clip)

    def _due(self) -> list[tuple[Notification, Clip | None]]:
        with session_scope() as s:
            rows = list(s.scalars(select(Notification).where(Notification.platform == self.t.platform, Notification.delivered_at.is_(None), ~Notification.failed,
                                                             Notification.next_try_at <= datetime.now(UTC)).order_by(Notification.id).limit(20)))
            return [(n, s.get(Clip, n.clip_id) if n.clip_id else None) for n in rows]

    async def deliver(self, n: Notification, clip: Clip | None) -> None:
        try:
            if clip is not None:
                await self._clip(n, clip)
            else:
                await self.t.send_text(n.chat_id, n.body)
            values = {"delivered_at": datetime.now(UTC)}
        except Exception as e:
            attempts = n.attempts + 1
            permanent = getattr(e, "permanent", False) or attempts >= MAX_DELIVERY_ATTEMPTS
            wait = getattr(e, "retry_after", None) or min(900, 5 * 2**attempts)
            log.warning("delivery %d failed (%d): %s", n.id, attempts, e)
            values = {"attempts": attempts, "failed": permanent, "next_try_at": datetime.now(UTC) + timedelta(seconds=wait)}
        await asyncio.to_thread(self._save, n.id, values)

    @staticmethod
    def _save(nid: int, values: dict) -> None:
        with session_scope() as s:
            s.execute(update(Notification).where(Notification.id == nid).values(**values))

    async def _clip(self, n: Notification, clip: Clip) -> None:
        path = Path(clip.path or "")
        if not path.is_file():
            await self.t.send_text(n.chat_id, f"{n.body}\nThe file is no longer on the server.")
        elif path.stat().st_size <= self.t.max_upload_bytes:
            await self.t.send_video(n.chat_id, path, n.body, clip)
        else:
            link = service.clip_link(clip.id)
            mb = path.stat().st_size / 1e6
            where = f"Download (valid {get_settings().link_ttl_hours} h): {link}" if link else f"On the server: {path}"
            await self.t.send_text(n.chat_id, f"{n.body}\nToo large to send here ({mb:.0f} MB). {where}")

    async def progress(self) -> None:
        for j in await asyncio.to_thread(self._watched):
            text = status_text(j)
            old = self._shown.get(j.id)
            if old and old[0] == text:
                continue
            finished = j.status not in ACTIVE
            now = asyncio.get_running_loop().time()
            if old and now - old[1] < 5 and not finished:
                continue
            try:
                if j.status_message_id:
                    await self.t.edit_text(j.chat_id, j.status_message_id, text)
                elif not finished:
                    mid = await self.t.send_text(j.chat_id, text)
                    await asyncio.to_thread(self._remember_message, j.id, mid)
            except Exception as e:  # progress is a nicety: never let it block real deliveries
                if j.id not in self._warned:
                    log.warning("progress message for %s failed: %s", j.id, e)
                    self._warned.add(j.id)
            self._shown[j.id] = (text, now)

    def _watched(self) -> list[Job]:
        recent = datetime.now(UTC) - timedelta(minutes=2)
        with session_scope() as s:
            return list(s.scalars(select(Job).options(selectinload(Job.video)).where(Job.platform == self.t.platform,
                                                                                      or_(Job.status.in_(ACTIVE), Job.finished_at > recent))))

    @staticmethod
    def _remember_message(job_id: str, mid: str) -> None:
        with session_scope() as s:
            s.execute(update(Job).where(Job.id == job_id).values(status_message_id=mid))


def split_text(text: str, limit: int) -> list[str]:
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", limit // 2, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return [*parts, text] if text else parts


def sd_notify(state: str) -> None:
    """systemd readiness/watchdog protocol; a no-op elsewhere."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.sendto(state.encode(), "\0" + addr[1:] if addr[0] == "@" else addr)


