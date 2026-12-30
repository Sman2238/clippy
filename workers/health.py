"""Health report. Run: python -m workers.health [--notify] ; exit code 0 = healthy."""
from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from agent.service import notify, redis_client
from config.settings import get_settings
from database.models import Job, JobStatus
from database.session import session_scope


def _db() -> str:
    with session_scope() as s:
        s.execute(text("SELECT 1"))
    return "ok"


def _redis() -> str:
    redis_client().ping()
    return "ok"


def _worker() -> str:
    from workers.celery_app import app

    replies = app.control.inspect(timeout=5).ping()
    if not replies:
        raise RuntimeError("no worker is answering")
    return f"{len(replies)} online"


def _bot(platform: str) -> Callable[[], str]:
    def check() -> str:
        if not redis_client().exists(f"heartbeat:{platform}"):
            raise RuntimeError("no heartbeat in the last 90 seconds")
        return "ok"
    return check


def _disk() -> str:
    s = get_settings()
    free = shutil.disk_usage(s.storage_dir).free / 2**30
    if free < s.min_free_disk_gb:
        raise RuntimeError(f"only {free:.1f} GB free")
    return f"{free:.0f} GB free"


def _stuck() -> str:
    old = datetime.now(UTC) - timedelta(seconds=get_settings().job_stale_seconds * 3)
    with session_scope() as s:
        n = s.scalar(select(func.count()).select_from(Job).where(Job.status == JobStatus.running, Job.heartbeat_at < old))
    if n:
        raise RuntimeError(f"{n} running jobs have no heartbeat")
    return "none"


def report() -> tuple[bool, dict[str, str]]:
    s = get_settings()
    checks = {"postgres": _db, "redis": _redis, "worker": _worker, "disk": _disk, "stuck_jobs": _stuck}
    if s.telegram_bot_token:
        checks["telegram"] = _bot("telegram")
    if s.discord_enabled:
        checks["discord"] = _bot("discord")
    out, ok = {}, True
    for name, fn in checks.items():
        try:
            out[name] = fn()
        except Exception as e:
            out[name], ok = f"FAIL: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}", False
    return ok, out


def main() -> int:
    ok, out = report()
    print(json.dumps({"healthy": ok, **out}, indent=2))
    if "--notify" in sys.argv and not ok:
        body = "Health check failed:\n" + "\n".join(f"{k}: {v}" for k, v in out.items() if v.startswith("FAIL"))
        for uid in get_settings().telegram_allowed_users[:1]:
            try:  # at most one message per problem per 6 hours
                bucket = int(datetime.now(UTC).timestamp() // 21600)
                notify("telegram", str(uid), body, dedupe_key=f"health:{bucket}:{'-'.join(sorted(k for k, v in out.items() if v.startswith('FAIL')))}"[:120])
            except Exception as e:
                print(f"could not queue a notification: {e}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
