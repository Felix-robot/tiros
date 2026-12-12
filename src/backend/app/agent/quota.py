"""Daily caps on model use.

Counted from AgentRun rows started since local midnight (WEB_SEARCH_TIMEZONE,
Asia/Shanghai by default), plus AiTokenUsage rows (profile insights) for the
token budgets:
- per user: the plan's runs and tokens (input + output) -> 429; free users get
  AGENT_DAILY_RUNS_PER_USER / AGENT_DAILY_TOKENS_PER_USER, Tiro Plus more
  (app/billing/plans.py);
- for the whole service: AGENT_DAILY_TOKENS_GLOBAL tokens -> 503, so one bad
  day cannot run up an unbounded model bill.
"""

import logging
import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import Session, col, select

from app.agent.models import AgentRun, AiTokenUsage, utc_now
from app.core.config import settings

logger = logging.getLogger(__name__)

USER_DAILY_LIMIT_MESSAGE = "今天的次数用完了，明天再来。想多用可以在「我 → 会员」开通"
GLOBAL_DAILY_LIMIT_MESSAGE = "今天的 AI 用量已达上限，请明天再试"


def local_day_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Start of today and of tomorrow in the service time zone, as UTC."""
    zone = ZoneInfo(settings.WEB_SEARCH_TIMEZONE)
    today = (now or utc_now()).astimezone(zone).date()
    start = datetime.combine(today, time.min, tzinfo=zone)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def _tokens() -> object:
    return func.coalesce(
        func.sum(col(AgentRun.input_tokens) + col(AgentRun.output_tokens)), 0
    )


def usage_today(session: Session, user_id: uuid.UUID) -> tuple[int, int]:
    start, _ = local_day_bounds()
    runs, tokens = session.exec(
        select(func.count(), _tokens()).where(  # type: ignore[call-overload]
            AgentRun.user_id == user_id, col(AgentRun.started_at) >= start
        )
    ).one()
    return int(runs), int(tokens) + _other_tokens(session, start, user_id)


def _other_tokens(
    session: Session, start: datetime, user_id: uuid.UUID | None = None
) -> int:
    statement = select(func.coalesce(func.sum(AiTokenUsage.tokens), 0)).where(
        col(AiTokenUsage.created_at) >= start
    )
    if user_id is not None:
        statement = statement.where(AiTokenUsage.user_id == user_id)
    return int(session.exec(statement).one())


def global_tokens_today(session: Session) -> int:
    start, _ = local_day_bounds()
    runs = session.exec(
        select(_tokens()).where(col(AgentRun.started_at) >= start)  # type: ignore[call-overload]
    ).one()
    return int(runs) + _other_tokens(session, start)


def _limits(session: Session, user_id: uuid.UUID) -> tuple[int, int]:
    """(runs, tokens) per day for this user's current plan (app/billing/plans.py)."""
    from app.billing.service import user_limits

    limits = user_limits(session, user_id)
    return limits.agent_runs_per_day, limits.agent_tokens_per_day


def tokens_left_today(session: Session, user_id: uuid.UUID) -> bool:
    """Whether background model work (profile insights) may still run today."""
    _, tokens = usage_today(session, user_id)
    return (
        tokens < _limits(session, user_id)[1]
        and global_tokens_today(session) < settings.AGENT_DAILY_TOKENS_GLOBAL
    )


def check_daily_quota(session: Session, user_id: uuid.UUID, *, new_run: bool) -> None:
    """Raise before a run is created (new_run) or retried."""
    _, reset_at = local_day_bounds()
    retry_after = str(max(1, int((reset_at - utc_now()).total_seconds())))
    runs, tokens = usage_today(session, user_id)
    max_runs, max_tokens = _limits(session, user_id)
    if (new_run and runs >= max_runs) or tokens >= max_tokens:
        raise HTTPException(
            status_code=429,
            detail={"code": "DAILY_LIMIT_REACHED", "message": USER_DAILY_LIMIT_MESSAGE},
            headers={"Retry-After": retry_after},
        )
    total = global_tokens_today(session)
    if total >= settings.AGENT_DAILY_TOKENS_GLOBAL:
        logger.error(
            "Global daily AI token budget exhausted: %s >= %s tokens",
            total,
            settings.AGENT_DAILY_TOKENS_GLOBAL,
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "AI_DAILY_BUDGET_EXHAUSTED",
                "message": GLOBAL_DAILY_LIMIT_MESSAGE,
            },
            headers={"Retry-After": retry_after},
        )
