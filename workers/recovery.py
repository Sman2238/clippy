"""Find jobs whose worker died and put them back in the queue. PostgreSQL is the truth; Redis is only a doorbell."""
from __future__ import annotations

import logging
import socket
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from agent.service import enqueue, notify, redis_client
from config.settings import get_settings
from database.models import Job, JobStatus
from database.session import session_scope

log = logging.getLogger(__name__)
HOST = socket.gethostname()


def recover(startup: bool = False) -> list[str]:
    s_ = get_settings()
    stale = datetime.now(UTC) - timedelta(seconds=s_.job_stale_seconds)
    orphan = or_(Job.heartbeat_at.is_(None), Job.heartbeat_at < stale)
    if startup:  # one worker service per host: anything this host was running before now is dead
        orphan = or_(orphan, Job.worker.startswith(f"{HOST}:"))
    revived, lost = [], []
    with session_scope() as s:
        for job in s.scalars(select(Job).where(Job.status == JobStatus.running, orphan).with_for_update(skip_locked=True)):
            if job.cancel_requested:
                job.status, job.stage, job.finished_at = JobStatus.cancelled, "cancelled", datetime.now(UTC)
            elif job.attempts >= s_.job_max_attempts:
                job.status, job.stage, job.finished_at = JobStatus.failed, "failed", datetime.now(UTC)
                job.error = f"The worker stopped {job.attempts} times in a row during “{job.stage}”."
                lost.append(job)
            else:
                job.status, job.worker, job.stage = JobStatus.queued, None, "resuming after a restart"
                revived.append(job.id)
    for job in lost:
        notify(job.platform, job.chat_id, f"Job {job.id} failed: {job.error}\nUse /retry {job.id} to continue from the last completed step.",
               dedupe_key=f"lost:{job.id}:{job.finished_at.isoformat()}")
    if not startup:
        from agent import autopilot

        try:
            autopilot.tick()
        except Exception:
            log.exception("the schedule could not be processed")  # must never stop recovery
    # Queued rows with an empty queue mean Redis lost the messages (or enqueueing failed). Duplicates are harmless: a job is claimed once.
    try:
        empty = redis_client().llen("clips") == 0
    except Exception:
        empty = False
    waiting: list[str] = []
    if startup or empty:
        with session_scope() as s:
            waiting = list(s.scalars(select(Job.id).where(Job.status == JobStatus.queued,
                                                          True if startup else Job.created_at < datetime.now(UTC) - timedelta(seconds=30)).order_by(Job.created_at)))
    for job_id in dict.fromkeys([*revived, *waiting]):
        enqueue(job_id)
    if revived:
        log.warning("recovered jobs: %s", ", ".join(revived))
    return revived


