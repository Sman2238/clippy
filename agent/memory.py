"""Long-term memory: typed preferences that change behaviour, plus free-form rules, notes and project facts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from config.settings import get_settings
from database.models import Memory
from database.session import session_scope
from tools.files import safe_name
from tools.specs import EditPlan, RenderStyle
from tools.story_specs import StoryStyle

Kind = Literal["preference", "rule", "note", "project"]
PLAN_KEYS = ("clip_count", "min_seconds", "max_seconds")
STYLE_KEYS = tuple(RenderStyle.model_fields)
STORY = "story."  # preferences of Gaming Story Mode, e.g. story.caption_size
PREFERENCE_KEYS = (*PLAN_KEYS, *STYLE_KEYS, "output_folder", *(STORY + k for k in StoryStyle.model_fields))


def explain(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in err['loc']) or 'plan'}: {err['msg']}" for err in e.errors())


def everything(owner: str) -> list[Memory]:
    with session_scope() as s:
        return list(s.scalars(select(Memory).where(Memory.owner == owner).order_by(Memory.kind, Memory.key)))


def preferences(owner: str) -> dict[str, str]:
    return {m.key: m.value for m in everything(owner) if m.kind == "preference"}


def story_preferences(owner: str) -> dict[str, str]:
    return {k.removeprefix(STORY): v for k, v in preferences(owner).items() if k.startswith(STORY)}


def rules_text(owner: str) -> str:
    return "\n".join(f"- {m.value}" for m in everything(owner) if m.kind == "rule")


def remember(owner: str, kind: Kind, key: str, value: str) -> None:
    key, value = key.strip()[:80], value.strip()[:2000]
    if not key or not value:
        raise ValueError("Both a name and a value are needed.")
    if kind == "preference":
        if key not in PREFERENCE_KEYS:
            raise ValueError(f"Unknown preference {key!r}. Available: {', '.join(PREFERENCE_KEYS)}")
        if key == "output_folder":
            value = safe_name(value, "clips")
        elif key.startswith(STORY):
            from agent.story_service import style_for

            style_for(owner, {key.removeprefix(STORY): value})
        else:
            build_plan(owner, {key: value})  # reject values that would break later jobs
    with session_scope() as s:
        s.execute(insert(Memory).values(owner=owner, kind=kind, key=key, value=value)
                  .on_conflict_do_update(constraint="uq_memory", set_={"value": value}))


def forget(owner: str, key: str) -> int:
    with session_scope() as s:
        return s.execute(delete(Memory).where(Memory.owner == owner, Memory.key == key.strip())).rowcount


def build_plan(owner: str, overrides: dict[str, Any]) -> EditPlan:
    """defaults <- remembered preferences <- what was asked for this time"""
    merged: dict[str, Any] = {k: v for k, v in preferences(owner).items() if k != "output_folder"}
    asked = {k: v for k, v in overrides.items() if v is not None}
    # "30 second clips" must win over a remembered longer minimum (and vice versa)
    if "max_seconds" in asked and "min_seconds" not in asked and float(merged.get("min_seconds", 20)) > float(asked["max_seconds"]) - 3:
        merged["min_seconds"] = max(5, float(asked["max_seconds"]) * 0.6)
    if "min_seconds" in asked and "max_seconds" not in asked and float(merged.get("max_seconds", 60)) < float(asked["min_seconds"]) + 3:
        merged["max_seconds"] = float(asked["min_seconds"]) * 1.6
    merged.update(asked)
    style = {k: (None if v == "none" and k in ("watermark", "logo", "music", "highlight_color") else v) for k, v in merged.items() if k in STYLE_KEYS}
    plan = EditPlan(focus=merged.get("focus", ""), style=RenderStyle(**style), **{k: merged[k] for k in PLAN_KEYS if k in merged})
    cap = get_settings().max_clips_per_job
    if plan.clip_count > cap:
        raise ValueError(f"At most {cap} clips per job (asked for {plan.clip_count}).")
    return plan
