"""The closed list of things the model may do. See TOOL_REGISTRY.md.

Every call is validated against a typed schema, runs as the requesting user, and is written to the audit table.
Tools marked `sensitive` are never executed from a model request: they are parked until the user approves them.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, or_, select, update

from agent import memory, service
from config.settings import get_settings
from database.models import ACTIVE, ApiUsage, Approval, Clip, Job, ToolCall, Video
from database.session import session_scope
from tools.files import AccessDenied, list_assets, list_media
from tools.ffmpeg import MediaError
from tools.specs import Aspect, CaptionTheme, EditPlan, Framing, Position, RenderStyle

log = logging.getLogger(__name__)


@dataclass
class Context:
    owner: str
    platform: str
    chat_id: str
    message: str = ""
    approvals: list[Approval] = field(default_factory=list)  # filled when a sensitive tool is requested


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[Args]
    fn: Callable[[Context, Any], Any]
    sensitive: bool = False
    summary: Callable[[Context, Any], str] | None = None

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.args.model_json_schema()}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, args: type[Args] = Args, *, sensitive: bool = False, summary=None):
    def deco(fn):
        REGISTRY[name] = Tool(name, description, args, fn, sensitive, summary)
        return fn
    return deco


def schemas() -> list[dict]:
    return [REGISTRY[k].schema() for k in sorted(REGISTRY)]  # stable order keeps the prompt cache valid


def _audit(ctx: Context, name: str, args: Any, ok: bool, result: str) -> None:
    with session_scope() as s:
        s.add(ToolCall(owner=ctx.owner, tool=name[:60], arguments=args if isinstance(args, dict) else {"raw": str(args)[:500]}, ok=ok, result=result[:2000]))


def execute(ctx: Context, name: str, raw: Any) -> tuple[str, bool]:
    """Run a tool requested by the model. -> (result text, ok)"""
    t = REGISTRY.get(name)
    try:
        if t is None:
            raise service.UserError(f"There is no tool called {name}.")
        args = t.args.model_validate(raw)
        if t.sensitive:
            summary = t.summary(ctx, args) if t.summary else t.description
            with session_scope() as s:
                a = Approval(owner=ctx.owner, tool=name, arguments=args.model_dump(), summary=summary)
                s.add(a)
            ctx.approvals.append(a)
            out, ok = f"Not done yet. The user is being shown Approve/Deny buttons for: {summary}", True
        else:
            out, ok = json.dumps(t.fn(ctx, args), default=str, ensure_ascii=False), True
    except ValidationError as e:
        out, ok = f"Invalid arguments: {memory.explain(e)}", False
    except (service.UserError, MediaError, AccessDenied, FileNotFoundError, ValueError) as e:
        out, ok = str(e), False
    except Exception:
        log.exception("tool %s failed", name)
        out, ok = "The tool failed unexpectedly; details are in the server log.", False
    _audit(ctx, name, raw, ok, out)
    return out, ok


def decide(owner: str, approval_id: str, approve: bool) -> str:
    """Called only from a button press or command by the user, never by the model."""
    with session_scope() as s:  # single-use: the status change is the lock
        a = s.scalar(update(Approval).where(Approval.id == approval_id, Approval.owner == owner, Approval.status == "pending")
                     .values(status="approved" if approve else "denied", decided_at=datetime.now(UTC)).returning(Approval))
    if not a:
        return "That request was already handled or does not exist."
    if not approve:
        return "Okay, nothing was changed."
    t = REGISTRY[a.tool]
    ctx = Context(owner, "", "")
    try:
        out, ok = str(t.fn(ctx, t.args.model_validate(a.arguments))), True
    except Exception as e:
        log.exception("approved tool %s failed", a.tool)
        out, ok = f"That failed: {e}", False
    _audit(ctx, a.tool, a.arguments, ok, out)
    return out


# ---------------------------------------------------------------- descriptions of our objects

def video_dict(v: Video) -> dict:
    return {"id": v.id, "name": v.name, "minutes": round(v.duration / 60, 1), "size": f"{v.width}x{v.height}", "added": v.created_at.strftime("%Y-%m-%d")}


def clip_dict(c: Clip) -> dict:
    return {"id": c.id, "job": c.job_id, "number": c.rank, "title": c.title, "seconds": round(c.end - c.start, 1), "from": round(c.start, 1),
            "status": c.status, "score": c.score, "file": c.path}


def job_dict(j: Job) -> dict:
    return {"id": j.id, "kind": j.kind, "video": j.video.name if j.video else j.source_ref, "status": j.status, "stage": j.stage,
            "percent": round(j.progress), "clips_done": sum(c.status == "done" for c in j.clips), "error": j.error,
            "created": j.created_at.strftime("%Y-%m-%d %H:%M")}


# ---------------------------------------------------------------- tools

@tool("list_videos", "List the source videos this user has added (newest first), plus files waiting in the server's upload folders.")
def _list_videos(ctx: Context, _: Args):
    return {"videos": [video_dict(v) for v in service.list_videos(ctx.owner)], "server_files": list_media(30)}


class StyleArgs(Args):
    """Leave anything the user did not mention unset: remembered preferences and defaults fill it in."""
    aspect: Aspect | None = None
    framing: Framing | None = Field(None, description=RenderStyle.model_fields["framing"].description)
    captions: CaptionTheme | None = Field(None, description="bold = big yellow highlight; karaoke = words fill green; box = purple block on the "
                                          "spoken word; comic = playful red; minimal = small plain; none = no captions")
    caption_position: Position | None = None
    highlight_color: str | None = Field(None, description="Hex colour such as #FFD400")
    background_color: str | None = Field(None, description="Hex colour behind framing=fit")
    progress_bar: bool | None = None
    watermark: str | None = Field(None, description="Short text, or 'none' to remove a remembered one")
    logo: str | None = Field(None, description="File name from list_assets, or 'none'")
    music: str | None = Field(None, description="File name from list_assets, or 'none'")
    music_volume: float | None = None
    normalize_audio: bool | None = None


class ClipJobArgs(StyleArgs):
    video: str = Field(description="'latest', a video id, a server file name, or a direct https:// link to a video file")
    clip_count: int | None = None
    min_seconds: float | None = None
    max_seconds: float | None = None
    focus: str | None = Field(None, description="What to look for or avoid, in the user's terms")


@tool("create_clips", "Start a background job: transcribe the video, find the best moments, edit, quality-check and deliver finished clips to this "
      "chat. Takes minutes to hours depending on length. Only call it when the user wants clips made.", ClipJobArgs)
def _create_clips(ctx: Context, a: ClipJobArgs):
    plan = memory.build_plan(ctx.owner, a.model_dump(exclude={"video"}))
    job, created = service.create_job(ctx.owner, ctx.platform, ctx.chat_id, a.video, plan, ctx.message)
    return {"job": job.id, "note": "started" if created else "an identical job is already running", "plan": plan.model_dump(exclude_none=True)}


class EditClipArgs(StyleArgs):
    clip_id: str
    start_shift: float = Field(0, ge=-120, le=120, description="Seconds to move the start; negative starts earlier")
    end_shift: float = Field(0, ge=-120, le=120, description="Seconds to move the end; positive ends later")


@tool("edit_clip", "Re-render one existing clip with a changed look or trimmed/extended start and end. The previous version is kept.", EditClipArgs)
def _edit_clip(ctx: Context, a: EditClipArgs):
    clip = service.get_clip(ctx.owner, a.clip_id)
    if "story" in clip.spec:
        raise service.UserError("That is a story video: change it with edit_story.")
    changes = a.model_dump(exclude={"clip_id", "start_shift", "end_shift"}, exclude_none=True)
    clean = {k: (None if v == "none" and k in ("watermark", "logo", "music") else v) for k, v in changes.items()}
    style = RenderStyle.model_validate(clip.spec["style"] | clean)
    base = clip.job.plan
    plan = EditPlan(clip_count=1, min_seconds=base["min_seconds"], max_seconds=base["max_seconds"], style=style)
    job, created = service.create_job(ctx.owner, ctx.platform, ctx.chat_id, clip.job.video_id, plan, ctx.message, kind="rerender",
                                      extra={"clip_id": clip.id, "start_shift": a.start_shift, "end_shift": a.end_shift})
    return {"job": job.id, "note": "started" if created else "already running"}


@tool("list_jobs", "Recent jobs with status and progress.")
def _list_jobs(ctx: Context, _: Args):
    return [job_dict(j) for j in service.list_jobs(ctx.owner)]


class JobArgs(Args):
    job_id: str = Field("latest", description="Job id or 'latest'")


@tool("job_details", "Status, plan, clips and error of one job.", JobArgs)
def _job_details(ctx: Context, a: JobArgs):
    j = service.get_job(ctx.owner, a.job_id)
    return job_dict(j) | {"plan": j.plan, "clips": [clip_dict(c) | {"quality": c.quality} for c in j.clips]}


@tool("cancel_job", "Stop a queued or running job. Clips already finished are kept.", JobArgs)
def _cancel(ctx: Context, a: JobArgs):
    return service.cancel_job(ctx.owner, a.job_id)


@tool("retry_job", "Resume a failed or cancelled job from its last completed step.", JobArgs)
def _retry(ctx: Context, a: JobArgs):
    return service.retry_job(ctx.owner, a.job_id)


class ListClipsArgs(Args):
    job_id: str | None = None


@tool("list_clips", "Finished clips, newest first, or those of one job.", ListClipsArgs)
def _list_clips(ctx: Context, a: ListClipsArgs):
    return [clip_dict(c) for c in service.list_clips(ctx.owner, a.job_id)]


class SendClipArgs(Args):
    clip_id: str


@tool("send_clip", "Send an existing clip to this chat again.", SendClipArgs)
def _send_clip(ctx: Context, a: SendClipArgs):
    c = service.get_clip(ctx.owner, a.clip_id)
    if not c.path or not Path(c.path).exists():
        raise service.UserError("That clip's file no longer exists.")
    service.notify(ctx.platform, ctx.chat_id, c.title, clip_id=c.id)
    return "On its way."


@tool("list_assets", "Music, logos, caption fonts and narrator voices available on the server.")
def _assets(ctx: Context, _: Args):
    return {"music": list_assets("music"), "logos": list_assets("logos")} | story_tools.assets()


@tool("read_memory", "Everything remembered about this user: preferences, rules, notes, project facts.")
def _read_memory(ctx: Context, _: Args):
    return [{"kind": m.kind, "key": m.key, "value": m.value} for m in memory.everything(ctx.owner)]


class RememberArgs(Args):
    kind: Literal["preference", "rule", "note", "project"] = Field(description="preference = default setting applied to every future job; rule = standing "
                                                                  "editorial instruction; note/project = other facts")
    key: str = Field(description=f"For preferences one of: {', '.join(memory.PREFERENCE_KEYS)}. Otherwise a short descriptive name.")
    value: str


@tool("remember", "Save something for future conversations. Use when the user states a lasting preference or rule, not for one-off choices.", RememberArgs)
def _remember(ctx: Context, a: RememberArgs):
    memory.remember(ctx.owner, a.kind, a.key, a.value)
    return "Saved."


class ForgetArgs(Args):
    key: str


@tool("forget", "Delete a remembered item by its key.", ForgetArgs)
def _forget(ctx: Context, a: ForgetArgs):
    return "Forgotten." if memory.forget(ctx.owner, a.key) else "Nothing was stored under that key."


@tool("usage", "AI spending today and this month against the budgets.")
def _usage(ctx: Context, _: Args):
    return usage_summary()


def usage_summary() -> dict:
    from agent.llm import spent_today

    now = datetime.now(UTC)
    s_ = get_settings()
    with session_scope() as s:
        month = s.execute(select(func.coalesce(func.sum(ApiUsage.cost_usd), 0), func.count(), func.coalesce(func.sum(ApiUsage.input_tokens + ApiUsage.cache_read_tokens + ApiUsage.cache_write_tokens), 0),
                                 func.coalesce(func.sum(ApiUsage.output_tokens), 0)).where(ApiUsage.created_at >= now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))).one()
    return {"today_usd": round(spent_today(), 4), "daily_budget_usd": s_.daily_budget_usd, "job_budget_usd": s_.job_budget_usd,
            "month_usd": round(float(month[0]), 4), "month_requests": month[1], "month_input_tokens": int(month[2]), "month_output_tokens": int(month[3])}


class DeleteVideoArgs(Args):
    video_id: str


def _video(ctx: Context, video_id: str) -> Video:
    with session_scope() as s:
        v = s.scalar(select(Video).where(Video.owner == ctx.owner, Video.id == video_id, ~Video.deleted))
    if not v:
        raise service.UserError(f"No video {video_id}.")
    return v


def _delete_summary(ctx: Context, a: DeleteVideoArgs) -> str:
    v = _video(ctx, a.video_id)
    return f"Permanently delete the original video “{v.name}” ({v.size_bytes / 1e6:.0f} MB)"


@tool("delete_original_video", "Permanently delete an original source file. Always needs the user's approval, which is requested automatically.",
      DeleteVideoArgs, sensitive=True, summary=_delete_summary)
def _delete_video(ctx: Context, a: DeleteVideoArgs):
    v = _video(ctx, a.video_id)
    path = Path(v.path).resolve()
    if get_settings().uploads.resolve() not in path.parents:
        raise service.UserError("That file is outside my uploads folder, so I won't delete it.")
    with session_scope() as s:
        if s.scalar(select(func.count()).select_from(Job).where(or_(Job.video_id == v.id, Job.plan["story"]["videos"].contains([v.id])), Job.status.in_(ACTIVE))):
            raise service.UserError("A job is still using that video.")
        if s.scalar(select(func.count()).select_from(Video).where(Video.path == v.path, Video.id != v.id, ~Video.deleted)):
            raise service.UserError("Another user's library refers to the same file.")
        s.execute(update(Video).where(Video.id == v.id).values(deleted=True))
    path.unlink(missing_ok=True)
    return f"Deleted {v.name}. Finished clips are untouched."


from tools import story_tools  # noqa: E402  registers the story tools; needs everything above
