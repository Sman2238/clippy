"""Schema. See DATABASE_SCHEMA.md."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class JobStatus(enum.StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


ACTIVE = (JobStatus.queued, JobStatus.running)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB, datetime: DateTime(timezone=True)}


class Video(Base):
    """An original source file. The file itself is never modified."""
    __tablename__ = "videos"
    id: Mapped[str] = mapped_column(String(12), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(300))
    path: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)  # telegram | discord | url:<host> | server | generated:<model> | stock:<library> | scenes:3d
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    duration: Mapped[float]
    width: Mapped[int]
    height: Mapped[int]
    fps: Mapped[float]
    has_audio: Mapped[bool]
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    card: Mapped[dict | None] = mapped_column(JSONB)     # what the footage library knows: game, environment, activities, look, gameplay
    license: Mapped[dict | None] = mapped_column(JSONB)  # where generated or stock footage came from, its terms and credit line
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (UniqueConstraint("owner", "sha256", name="uq_video_owner_sha"),)


class Narration(Base):
    """A voice track for story mode: a recording from the user (an original, never modified) or generated speech."""
    __tablename__ = "narrations"
    id: Mapped[str] = mapped_column(String(12), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # recorded | generated
    name: Mapped[str] = mapped_column(String(300))
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    duration: Mapped[float]
    script: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(20))
    voice: Mapped[str | None] = mapped_column(String(80))
    tts_key: Mapped[str | None] = mapped_column(String(64), index=True)  # same text + voice = reuse instead of paying again
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (UniqueConstraint("owner", "sha256", name="uq_narration_owner_sha"),)


class StoryIdea(Base):
    """Every story ever written, so that none is told twice."""
    __tablename__ = "story_ideas"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    job_id: Mapped[str] = mapped_column(String(12), unique=True)
    genre: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    premise: Mapped[str] = mapped_column(Text)
    script: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Schedule(Base):
    """Standing order: so many videos a day, spread over the given hours."""
    __tablename__ = "schedules"
    id: Mapped[str] = mapped_column(String(12), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    platform: Mapped[str] = mapped_column(String(20))
    chat_id: Mapped[str] = mapped_column(String(40))
    per_day: Mapped[int]
    genres: Mapped[list] = mapped_column(JSONB)
    topic: Mapped[str] = mapped_column(Text, default="", server_default="")
    seconds: Mapped[int]
    first_hour: Mapped[int]
    last_hour: Mapped[int]
    timezone: Mapped[str] = mapped_column(String(60))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    made: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_slot: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Analysis(Base):
    """Cached per-file results (transcript, scenes, ...), reused by every job on the same content."""
    __tablename__ = "analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(80))  # includes model/version, e.g. transcript:small:auto
    data: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (UniqueConstraint("sha256", "kind", name="uq_analysis"),)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(12), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    platform: Mapped[str] = mapped_column(String(20))
    chat_id: Mapped[str] = mapped_column(String(40))
    source_ref: Mapped[str] = mapped_column(Text)  # video id, https URL, or file name; resolved by the ingest stage
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id"))
    kind: Mapped[str] = mapped_column(String(20), default="clips")  # clips | rerender | story
    instructions: Mapped[str] = mapped_column(Text, default="")
    plan: Mapped[dict[str, Any]]  # tools.specs.EditPlan, or {"story": tools.story_specs.StoryPlan}
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)  # checkpoints
    status: Mapped[str] = mapped_column(String(12), default=JobStatus.queued, index=True)
    stage: Mapped[str] = mapped_column(String(200), default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(String(64))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    worker: Mapped[str | None] = mapped_column(String(120))
    heartbeat_at: Mapped[datetime | None]
    status_message_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    video: Mapped[Video | None] = relationship()
    clips: Mapped[list[Clip]] = relationship(back_populates="job", order_by="Clip.rank")
    __table_args__ = (
        # the database, not application code, guarantees no two identical jobs are active at once
        Index("uq_active_job", "dedupe_key", unique=True, postgresql_where=text("status IN ('queued','running')")),
    )


class Clip(Base):
    __tablename__ = "clips"
    id: Mapped[str] = mapped_column(String(12), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    rank: Mapped[int]
    title: Mapped[str] = mapped_column(String(300))
    start: Mapped[float]
    end: Mapped[float]
    candidate: Mapped[dict[str, Any]]
    spec: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|done|rejected|failed
    path: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    score: Mapped[float | None]
    quality: Mapped[dict[str, Any] | None]
    renders: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    job: Mapped[Job] = relationship(back_populates="clips")
    __table_args__ = (UniqueConstraint("job_id", "rank", name="uq_clip_rank"),)


class Memory(Base):
    __tablename__ = "memories"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # preference | rule | note | project
    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    __table_args__ = (UniqueConstraint("owner", "kind", "key", name="uq_memory"),)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    role: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ToolCall(Base):
    """Audit trail of everything the model asked to run."""
    __tablename__ = "tool_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80))
    tool: Mapped[str] = mapped_column(String(60))
    arguments: Mapped[dict[str, Any]]
    ok: Mapped[bool]
    result: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Approval(Base):
    """A sensitive action parked until a human presses Approve."""
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(12), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    tool: Mapped[str] = mapped_column(String(60))
    arguments: Mapped[dict[str, Any]]
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending|approved|denied
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    decided_at: Mapped[datetime | None]


class ApiUsage(Base):
    __tablename__ = "api_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    job_id: Mapped[str | None] = mapped_column(String(12), index=True)
    purpose: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cache_write_tokens: Mapped[int]
    cache_read_tokens: Mapped[int]
    cost_usd: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Notification(Base):
    """Outbox: workers write here, the bot that owns the platform delivers. Survives restarts of either."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    platform: Mapped[str] = mapped_column(String(20))
    chat_id: Mapped[str] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(Text)
    clip_id: Mapped[str | None] = mapped_column(String(12))
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime] = mapped_column(server_default=func.now())
    delivered_at: Mapped[datetime | None]
    failed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (
        Index("ix_outbox", "platform", "next_try_at", postgresql_where=text("delivered_at IS NULL AND NOT failed")),
    )
