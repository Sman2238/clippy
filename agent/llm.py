"""Claude access: one client, one place where budgets are enforced and usage is recorded."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select

from config.pricing import cost_usd
from config.settings import get_settings
from database.models import ApiUsage
from database.session import session_scope

log = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)
# Haiku has no server-side fallback. For the others: if a safety classifier declines a request, the API retries it on a suitable fallback model in the same call.
FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


class LLMError(RuntimeError):
    """User-presentable failure of an AI step."""


class BudgetExceeded(LLMError):
    pass


@lru_cache
def _client() -> anthropic.Anthropic:
    key = get_settings().anthropic_api_key
    if not key:
        raise LLMError("ANTHROPIC_API_KEY is not configured on the server.")
    return anthropic.Anthropic(api_key=key.get_secret_value(), max_retries=4)


def spent_today() -> float:
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with session_scope() as s:
        return float(s.scalar(select(func.coalesce(func.sum(ApiUsage.cost_usd), 0.0)).where(ApiUsage.created_at >= midnight)))


def spent_on_job(job_id: str) -> float:
    """Claude only: pictures and voices have their own limits."""
    with session_scope() as s:
        return float(s.scalar(select(func.coalesce(func.sum(ApiUsage.cost_usd), 0.0)).where(ApiUsage.job_id == job_id, ApiUsage.purpose.not_in(("visuals", "voice")))))


def record_cost(owner: str, job_id: str | None, purpose: str, model: str, usd: float) -> None:
    """Paid services other than Claude count against the same daily budget."""
    with session_scope() as s:
        s.add(ApiUsage(owner=owner, job_id=job_id, purpose=purpose, model=model[:80], input_tokens=0, output_tokens=0, cache_write_tokens=0, cache_read_tokens=0, cost_usd=usd))


def check_daily_budget(extra: float = 0) -> None:
    s = get_settings()
    if (d := spent_today()) + extra > s.daily_budget_usd:
        raise BudgetExceeded(f"Today's budget does not allow this (${d:.2f} of ${s.daily_budget_usd:.2f} used). It resets at midnight UTC.")


class LLM:
    def __init__(self, owner: str, job_id: str | None = None):
        self.owner, self.job_id = owner, job_id

    def _check_budget(self) -> None:
        s = get_settings()
        if (d := spent_today()) >= s.daily_budget_usd:
            raise BudgetExceeded(f"Today's AI budget is used up (${d:.2f} of ${s.daily_budget_usd:.2f}). It resets at midnight UTC.")
        if self.job_id and (j := spent_on_job(self.job_id)) >= s.job_budget_usd:
            raise BudgetExceeded(f"This job reached its AI budget (${j:.2f} of ${s.job_budget_usd:.2f}).")

    def _record(self, purpose: str, r: Any) -> None:
        u = r.usage
        cw, cr = u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0
        with session_scope() as s:
            s.add(ApiUsage(owner=self.owner, job_id=self.job_id, purpose=purpose, model=r.model, input_tokens=u.input_tokens,
                           output_tokens=u.output_tokens, cache_write_tokens=cw, cache_read_tokens=cr,
                           cost_usd=cost_usd(r.model, u.input_tokens, u.output_tokens, cw, cr)))

    def _create(self, purpose: str, **kw) -> Any:
        self._check_budget()
        try:
            s = get_settings()
            model = s.claude_writer_model if purpose.startswith("script") and s.claude_writer_model else s.claude_model
            r = _client().beta.messages.create(model=model, **({} if "haiku" in model else FALLBACK), **kw)
        except anthropic.AuthenticationError as e:
            raise LLMError("The Anthropic API key was rejected.") from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError("The Anthropic API key does not have access to this model.") from e
        except anthropic.BadRequestError as e:
            raise LLMError(f"The AI request was rejected: {e.message}") from e
        self._record(purpose, r)
        return r

    def structured(self, purpose: str, system: str, content: list[dict] | str, schema: type[M], *, effort: str | None = None, max_tokens: int = 16000) -> M:
        """Ask for output that conforms to `schema`. One resend if the reply doesn't validate."""
        problem = ""
        for _ in range(2):
            r = self._create(purpose, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": content}],
                             output_config={"effort": effort or get_settings().claude_effort,
                                            "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}})
            if r.stop_reason == "refusal":
                raise LLMError("The AI declined to analyse this content.")
            text = next((b.text for b in reversed(r.content) if b.type == "text"), "")
            if r.stop_reason == "end_turn":
                try:
                    return schema.model_validate_json(text)
                except ValidationError as e:
                    problem = str(e)
            else:
                problem = f"stop_reason={r.stop_reason}"
            log.warning("%s: unusable structured reply (%s)", purpose, problem[:300])
        raise LLMError(f"The AI returned an unusable reply during {purpose}.")

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Any:
        return self._create("chat", max_tokens=8000, system=system, messages=messages, tools=tools,
                            cache_control={"type": "ephemeral"}, output_config={"effort": get_settings().claude_effort})
