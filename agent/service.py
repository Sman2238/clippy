"""Job, clip and video operations shared by the agent's tools, both bots and the worker."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import shutil
import time
from pathlib import Path
from typing import Any

import redis
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from config.settings import get_settings
from database.models import ACTIVE, Clip, Job, JobStatus, Notification, Video
from database.session import session_scope
from tools.files import resolve_asset, resolve_media, sha256, validate_video
from tools.specs import EditPlan

log = logging.getLogger(__name__)


class UserError(RuntimeError):
    """A problem to show the user as is."""


# ---------------------------------------------------------------- videos

def register_video(owner: str, path: Path, source: str, name: str | None = None) -> Video:
    """Validate a file and record it. The same content is only recorded once per owner."""
    info = validate_video(path)
    digest = sha256(path)
    with session_scope() as s:
        v = s.scalar(select(Video).where(Video.owner == owner, Video.sha256 == digest))
        if v:
            if v.deleted or not Path(v.path).exists():
                v.path, v.deleted = str(path), False
            return v
        v = Video(owner=owner, name=(name or path.name)[:300], path=str(path), source=source, sha256=digest, size_bytes=info.size_bytes,
                  duration=info.duration, width=info.width, height=info.height, fps=info.fps, has_audio=info.has_audio)
        s.add(v)
        return v


def list_videos(owner: str, limit: int = 20) -> list[Video]:
    with session_scope() as s:
        return list(s.scalars(select(Video).where(Video.owner == owner, ~Video.deleted).order_by(Video.created_at.desc()).limit(limit)))


def resolve_ref(owner: str, ref: str) -> tuple[str, str | None]:
    """-> (normalised reference, video id if already registered). Cheap: no hashing or downloading here."""
    ref = ref.strip()
    vids = list_videos(owner, 200)
    if ref.lower() in ("latest", "last", ""):
        vids = [v for v in vids if not v.source.startswith(("scenes:", "generated:", "stock:"))]  # what the user sent, not what was made for a story
        if not vids:
            raise UserError("There is no video yet. Send me one, a direct link, or put a file in the uploads folder.")
        return vids[0].id, vids[0].id
    if ref.startswith("https://"):
        return ref, None
    if "://" in ref:
        raise UserError("Only https:// links are accepted.")
    for v in vids:
        if ref in (v.id, v.name):
            return v.id, v.id
    path = str(resolve_media(ref))
    known = next((v for v in vids if v.path == path), None)
    return (known.id, known.id) if known else (path, None)


# ---------------------------------------------------------------- jobs

def enqueue(job_id: str, countdown: float = 0) -> None:
    """Best effort: the database row is the source of truth, and recovery re-sends anything Redis lost."""
    from workers.celery_app import app

    try:
        app.send_task("workers.tasks.run_job", args=[job_id], countdown=countdown or None)
    except Exception:
        log.exception("could not enqueue %s; recovery will retry", job_id)


def create_job(owner: str, platform: str, chat_id: str, ref: str, plan: EditPlan, instructions: str = "", kind: str = "clips",
               extra: dict[str, Any] | None = None) -> tuple[Job, bool]:
    """-> (job, created). An identical job that is still active is returned instead of starting a second one."""
    if plan.style.music:
        resolve_asset("music", plan.style.music)
    if plan.style.logo:
        resolve_asset("logos", plan.style.logo)
    norm, video_id = resolve_ref(owner, ref)
    return start_job(owner, platform, chat_id, kind, norm, video_id, plan.model_dump() | ({"rerender": extra} if extra else {}), instructions)


def start_job(owner: str, platform: str, chat_id: str, kind: str, norm: str, video_id: str | None, data: dict[str, Any], instructions: str,
              limit: int | None = None) -> tuple[Job, bool]:
    key = hashlib.sha256(json.dumps([owner, kind, norm, data], sort_keys=True).encode()).hexdigest()
    limit = limit or get_settings().max_active_jobs_per_user
    try:
        with session_scope() as s:
            same = s.scalar(select(Job).where(Job.dedupe_key == key, Job.status.in_(ACTIVE)))
            if same:
                return same, False
            active = s.scalar(select(func.count()).select_from(Job).where(Job.owner == owner, Job.status.in_(ACTIVE)))
            if active >= limit:
                raise UserError(f"You already have {active} active jobs (limit {limit}). Cancel one or wait for one to finish.")
            job = Job(owner=owner, platform=platform, chat_id=str(chat_id), source_ref=norm, video_id=video_id, kind=kind,
                      instructions=instructions[:4000], plan=data, state={}, dedupe_key=key)
            s.add(job)
    except IntegrityError:  # two identical requests raced; the unique index let one through
        with session_scope() as s:
            return s.scalars(select(Job).where(Job.dedupe_key == key, Job.status.in_(ACTIVE))).one(), False
    enqueue(job.id)
    return job, True


def get_job(owner: str, job_id: str) -> Job:
    with session_scope() as s:
        q = select(Job).options(selectinload(Job.clips), selectinload(Job.video)).where(Job.owner == owner)
        q = q.order_by(Job.created_at.desc()).limit(1) if job_id in ("", "latest", "last") else q.where(Job.id == job_id)
        job = s.scalar(q)
        if not job:
            raise UserError(f"No job {job_id}." if job_id else "You have no jobs yet.")
        return job


def list_jobs(owner: str, limit: int = 10, active_only: bool = False) -> list[Job]:
    with session_scope() as s:
        q = select(Job).options(selectinload(Job.video), selectinload(Job.clips)).where(Job.owner == owner)
        if active_only:
            q = q.where(Job.status.in_(ACTIVE))
        return list(s.scalars(q.order_by(Job.created_at.desc()).limit(limit)))


def cancel_job(owner: str, job_id: str) -> str:
    job = get_job(owner, job_id)
    with session_scope() as s:
        done = s.execute(update(Job).where(Job.id == job.id, Job.status == JobStatus.queued)
                         .values(status=JobStatus.cancelled, stage="cancelled", finished_at=func.now())).rowcount
        if done:
            return f"Job {job.id} cancelled."
        asked = s.execute(update(Job).where(Job.id == job.id, Job.status == JobStatus.running).values(cancel_requested=True)).rowcount
    return f"Stopping job {job.id}…" if asked else f"Job {job.id} is already {job.status}."


def retry_job(owner: str, job_id: str) -> str:
    job = get_job(owner, job_id)
    s_ = get_settings()
    if job.status not in (JobStatus.failed, JobStatus.cancelled):
        raise UserError(f"Job {job.id} is {job.status}; only failed or cancelled jobs can be retried.")
    parked, work = s_.failed / job.id, s_.processing / job.id
    if parked.exists() and not work.exists():
        shutil.move(parked, work)
    try:
        with session_scope() as s:
            s.execute(update(Job).where(Job.id == job.id).values(status=JobStatus.queued, stage="queued", attempts=0, error=None, worker=None,
                                                                 cancel_requested=False, finished_at=None, status_message_id=None))
    except IntegrityError:
        raise UserError("An identical job is already running.") from None
    enqueue(job.id)
    return f"Job {job.id} is queued again and will continue from its last completed step."


# ---------------------------------------------------------------- clips

def list_clips(owner: str, job_id: str | None = None, limit: int = 30) -> list[Clip]:
    with session_scope() as s:
        q = select(Clip).join(Job).where(Job.owner == owner, Clip.path.is_not(None))
        q = q.where(Clip.job_id == job_id).order_by(Clip.rank) if job_id else q.order_by(Clip.created_at.desc())
        return list(s.scalars(q.limit(limit)))


def get_clip(owner: str, clip_id: str) -> Clip:
    with session_scope() as s:
        c = s.scalar(select(Clip).options(selectinload(Clip.job)).join(Job).where(Job.owner == owner, Clip.id == clip_id))
        if not c:
            raise UserError(f"No clip {clip_id}.")
        return c


def notify(platform: str, chat_id: str, body: str, clip_id: str | None = None, dedupe_key: str | None = None) -> None:
    with session_scope() as s:
        s.execute(insert(Notification).values(platform=platform, chat_id=str(chat_id), body=body, clip_id=clip_id, dedupe_key=dedupe_key)
                  .on_conflict_do_nothing(index_elements=["dedupe_key"]))


# ---------------------------------------------------------------- signed links

def _sign(clip_id: str, expires: int) -> str:
    key = get_settings().link_signing_key
    if not key:
        raise RuntimeError("LINK_SIGNING_KEY is not set")
    return hmac.new(key.get_secret_value().encode(), f"{clip_id}.{expires}".encode(), hashlib.sha256).hexdigest()


def clip_link(clip_id: str) -> str | None:
    s = get_settings()
    if not (s.public_base_url and s.link_signing_key):
        return None
    exp = int(time.time()) + s.link_ttl_hours * 3600
    return f"{s.public_base_url.rstrip('/')}/d/{clip_id}/{exp}/{_sign(clip_id, exp)}"


def verify_link(clip_id: str, expires: str, signature: str) -> bool:
    if not expires.isascii() or not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(_sign(clip_id, int(expires)), signature)


def redis_client() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=5, socket_connect_timeout=5, decode_responses=True)


def spent_line(job_id: str) -> str:
    from agent.llm import spent_on_job

    cost = spent_on_job(job_id)
    return f"\nAI cost: ${cost:.2f}" if cost else ""
