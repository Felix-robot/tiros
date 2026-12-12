import hashlib
import json
import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlmodel import Session, col, or_, select

from app.agent.checkpoints import CheckpointStore, SqlCheckpointStore
from app.agent.context import ContextBuilder
from app.agent.guardrails import AgentGuardrails
from app.agent.intent import (
    PLATFORM_ROSTER_REPLY,
    IntentType,
    infer_intent_decision,
    infer_interaction_mode,
)
from app.agent.memory import MemoryError, decide_memory_proposal
from app.agent.models import (
    AgentApproval,
    AgentDefinition,
    AgentMessage,
    AgentPreference,
    AgentRun,
    AgentSession,
    AgentSessionSummary,
    AgentStep,
    AgentToolCall,
    MemoryProposal,
    OutboxEvent,
    Profile,
    utc_now,
)
from app.agent.people_finder import CLARIFY_REPLY, people_reply, understand_query
from app.agent.providers import FakeLLMProvider, LLMProvider, OpenAIProvider
from app.agent.schemas import (
    AgentRunCreate,
    FinalDecision,
    ToolCallDecision,
    ToolResult,
)
from app.agent.state_machine import TERMINAL_STATUSES, RunStatus, ensure_transition
from app.agent.tools import ToolContext, ToolError, ToolRegistry, ToolRisk
from app.community.models import CommunityMembership
from app.community.policy import active_membership_for
from app.core.config import settings
from app.marketplace.service import run_matching
from app.persona.insights import (
    insights_due,
    maybe_generate_insights,
    take_insight_reminder,
)
from app.persona.service import apply_profile_proposal, sync_public_tags
from app.research.service import (
    build_card,
    recommend_members,
    refund_research_usage,
)

logger = logging.getLogger(__name__)

# 「把需求发出去：…」 (the button under people results) → the need itself.
_PUBLISH_PREFIX = re.compile(
    r"^(?:请|帮我)?把?(?:这条)?(?:找人)?需求(?:发出去|发布出去|发布)[：:，,\s]*"
)


class AgentNotFoundError(LookupError):
    pass


class AgentConflictError(ValueError):
    pass


class ModelUnavailableError(RuntimeError):
    pass


def build_provider() -> LLMProvider:
    if settings.LLM_PROVIDER == "openai":
        if not settings.LLM_API_KEY:
            raise RuntimeError("LLM_API_KEY is required when LLM_PROVIDER=openai")
        return OpenAIProvider(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
            model=settings.LLM_MODEL,
            fast_model=settings.LLM_FAST_MODEL,
            reasoning_model=settings.LLM_REASONING_MODEL,
            enable_thinking=settings.LLM_ENABLE_THINKING,
        )
    return FakeLLMProvider()


def canonical_hash(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class AgentService:
    def __init__(
        self,
        session: Session,
        *,
        provider: LLMProvider | None = None,
        registry: ToolRegistry | None = None,
        checkpoint_store: CheckpointStore | None = None,
        guardrails: AgentGuardrails | None = None,
        context_builder: ContextBuilder | None = None,
    ) -> None:
        self.session = session
        self.provider = provider or build_provider()
        self.registry = registry or ToolRegistry()
        self.checkpoints = checkpoint_store or SqlCheckpointStore(session)
        self.guardrails = guardrails or AgentGuardrails()
        self.context_builder = context_builder or ContextBuilder(
            session, max_tokens=settings.AGENT_CONTEXT_MAX_TOKENS
        )

    def create_session(self, *, user_id: uuid.UUID, title: str | None) -> AgentSession:
        agent_session = AgentSession(owner_id=user_id, title=title)
        self.session.add(agent_session)
        self.session.commit()
        self.session.refresh(agent_session)
        return agent_session

    def run_for_message(
        self, agent_session_id: uuid.UUID, client_message_id: uuid.UUID
    ) -> AgentRun | None:
        """The run an already-sent message started (idempotent replays)."""
        duplicate = self.session.exec(
            select(AgentMessage).where(
                AgentMessage.session_id == agent_session_id,
                AgentMessage.client_message_id == client_message_id,
            )
        ).first()
        if duplicate and duplicate.run_id:
            return self.session.get(AgentRun, duplicate.run_id)
        return None

    def create_run(
        self,
        *,
        agent_session: AgentSession,
        user_id: uuid.UUID,
        payload: AgentRunCreate,
        trace_id: str | None = None,
    ) -> AgentRun:
        if agent_session.owner_id != user_id:
            raise AgentNotFoundError("Agent session not found")
        run = self.run_for_message(agent_session.id, payload.message.client_message_id)
        if run is not None:
            return run
        active_definition = self.session.exec(
            select(AgentDefinition).where(AgentDefinition.status == "PUBLISHED")
        ).first()
        preference = self.session.get(AgentPreference, user_id)
        intent = infer_intent_decision(payload.message.content)
        client_context = dict(payload.client_context)
        active_community_id = self._resolve_active_community(
            user_id=user_id,
            claimed_id=client_context.get("active_community_id"),
        )
        if active_community_id:
            client_context["active_community_id"] = str(active_community_id)
        else:
            client_context.pop("active_community_id", None)
        is_research = intent.intent == IntentType.WEB_SEARCH
        run = AgentRun(
            session_id=agent_session.id,
            user_id=user_id,
            status=RunStatus.RECEIVED,
            agent_definition_version=(
                active_definition.version if active_definition else "personal-agent-v1"
            ),
            model_provider=self.provider.name,
            model_name=self.provider.model,
            trace_id=trace_id,
            checkpoint={
                "client_context": client_context,
                "mode": infer_interaction_mode(payload.message.content),
                "intent": intent.model_dump(mode="json"),
                "intent_type": intent.intent.value,
                "communication_style": preference.communication_style
                if preference
                else "",
                "use_memory": preference.use_memory if preference else True,
                "use_public_tags": preference.use_public_tags if preference else True,
                "preference_version": preference.version if preference else 0,
                "active_community_id": (
                    str(active_community_id) if active_community_id else None
                ),
            },
            max_model_calls=settings.AGENT_MAX_MODEL_CALLS,
            max_tool_calls=settings.AGENT_MAX_TOOL_CALLS,
            max_total_tokens=(
                settings.AGENT_RESEARCH_MAX_TOTAL_TOKENS
                if is_research
                else settings.AGENT_MAX_TOTAL_TOKENS
            ),
            max_estimated_cost=settings.AGENT_MAX_ESTIMATED_COST,
            deadline_at=utc_now()
            + timedelta(
                seconds=(
                    settings.AGENT_RESEARCH_RUN_TIMEOUT_SECONDS
                    if is_research
                    else settings.AGENT_RUN_TIMEOUT_SECONDS
                )
            ),
        )
        self.session.add(run)
        self.session.flush()
        self._append_message(
            agent_session,
            role="user",
            content=payload.message.content,
            run_id=run.id,
            client_message_id=payload.message.client_message_id,
        )
        self._append_step(run, "agent.run.started", {"status": run.status})
        self.session.commit()
        self.session.refresh(run)
        return run

    def _resolve_active_community(
        self, *, user_id: uuid.UUID, claimed_id: object
    ) -> uuid.UUID | None:
        """Resolve community scope from server-owned membership state only."""

        if claimed_id:
            try:
                community_id = uuid.UUID(str(claimed_id))
            except TypeError, ValueError, AttributeError:
                community_id = None
            if community_id and active_membership_for(
                self.session, community_id, user_id
            ):
                return community_id
        memberships = self.session.exec(
            select(CommunityMembership).where(
                CommunityMembership.user_id == user_id,
                CommunityMembership.status == "ACTIVE",
            )
        ).all()
        if len(memberships) == 1:
            return memberships[0].community_id
        return None

    def process_run(self, run_id: uuid.UUID) -> AgentRun:
        run = self._get_run(run_id)
        if run.status == RunStatus.RECEIVED:
            self._transition(run, RunStatus.CONTEXT_BUILDING)
            self._transition(run, RunStatus.PLANNING)
        elif run.status != RunStatus.PLANNING:
            return run

        try:
            while run.status == RunStatus.PLANNING:
                observation = run.checkpoint.get("last_tool_result") or {}
                if (
                    run.checkpoint.get("mode") == "CREATE_REQUEST"
                    and run.checkpoint.get("client_context", {}).get(
                        "match_after_publish"
                    )
                    is True
                    and observation.get("code") == "REQUEST_PUBLISHED"
                ):
                    self._match_published_request(
                        run, uuid.UUID(observation["data"]["request_id"])
                    )
                    break
                self._assert_budget(run)
                if "PLATFORM_ROSTER" in (
                    (run.checkpoint.get("intent") or {}).get("reason_codes") or []
                ):
                    # "平台上所有用户有哪些": not a web search, and the user
                    # list is not something we hand out.
                    self._respond_and_complete(run, PLATFORM_ROSTER_REPLY)
                    break
                people_step = self._people_search_step(run)
                if isinstance(people_step, str):
                    # Too vague to search at all: one short question.
                    self._respond_and_complete(run, people_step)
                    break
                if people_step is not None:
                    # 一键找人 runs the search tool itself (no model choice,
                    # no draft); publishing still pauses for approval.
                    if run.tool_calls >= run.max_tool_calls:
                        raise AgentConflictError("Agent tool-call limit exceeded")
                    if self._handle_tool_decision(run, people_step):
                        break
                    self.session.commit()
                    continue
                if self._must_search(run) and not self._web_research_enabled():
                    # Search is not configured: say so instead of letting the
                    # model answer "帮我查" from memory without sources.
                    text, card = build_card(
                        {
                            "status": "failed",
                            "question": self._last_user_text(run)[:500],
                            "sources": [],
                        },
                        report=None,
                    )
                    self._respond_and_complete(run, text, content_json=card)
                    break
                if run.model_calls >= run.max_model_calls:
                    raise AgentConflictError("Agent model-call limit exceeded")
                try:
                    tool_schemas = self._tool_schemas_for_run(run)
                    context = self.context_builder.build(run, tools=tool_schemas)
                    if (
                        run.input_tokens + run.output_tokens + context.estimated_tokens
                        > run.max_total_tokens
                    ):
                        raise AgentConflictError("Agent token budget exceeded")
                    decision = self.provider.decide(
                        messages=context.messages,
                        tools=tool_schemas,
                        checkpoint=self.checkpoints.load(run),
                    )
                except Exception as exc:
                    if isinstance(exc, AgentConflictError):
                        raise
                    raise ModelUnavailableError("LLM provider unavailable") from exc
                run.model_calls += 1
                selected_model = getattr(self.provider, "last_model", None)
                if isinstance(selected_model, str):
                    run.model_name = selected_model
                output_tokens = max(1, len(decision.model_dump_json()) // 4)
                run.input_tokens += context.estimated_tokens
                run.output_tokens += output_tokens
                run.estimated_cost += (
                    (context.estimated_tokens + output_tokens)
                    / 1000
                    * settings.AGENT_ESTIMATED_COST_PER_1K_TOKENS
                )
                run.checkpoint = {
                    **run.checkpoint,
                    "context_meta": {
                        "memory_ids": [str(item) for item in context.memory_ids],
                        "estimated_tokens": context.estimated_tokens,
                        "truncated": context.truncated,
                    },
                }
                self.session.add(run)
                if (
                    isinstance(decision, FinalDecision)
                    and self._must_search(run)
                    and self._web_research_enabled()
                ):
                    # "帮我查" must always search, even if the model tried to
                    # answer from memory.
                    decision = ToolCallDecision(
                        tool_name="web_research",
                        arguments={
                            "question": self._last_user_text(run)[:500] or "帮我查",
                            "sub_questions": [],
                        },
                    )
                if isinstance(decision, FinalDecision):
                    research = run.checkpoint.get("research")
                    if research and research.get("status") == "quota_exceeded":
                        self._respond_and_complete(
                            run,
                            f"{decision.message}\n\n（今天的检索次数已用完，"
                            "以上回答只基于已有的对话内容）",
                        )
                    elif research:
                        text, card = build_card(
                            research,
                            report=decision.message,
                            recommendation=self._safe_recommendation(
                                run, str(research.get("question") or "")
                            ),
                        )
                        self._respond_and_complete(run, text, content_json=card)
                    else:
                        self._respond_and_complete(run, decision.message)
                    break
                if isinstance(decision, ToolCallDecision):
                    if run.tool_calls >= run.max_tool_calls:
                        raise AgentConflictError("Agent tool-call limit exceeded")
                    paused = self._handle_tool_decision(run, decision)
                    if paused:
                        break
                    # Persist completed draft/read tools before another model call.
                    # A provider outage must never roll back already useful work.
                    self.session.commit()
            self.session.commit()
            if run.status == RunStatus.COMPLETED:
                self._after_completed(run)
        except ModelUnavailableError as exc:
            self.session.rollback()
            run = self._get_run(run_id)
            if run.status not in TERMINAL_STATUSES:
                self._transition(run, RunStatus.FAILED_RETRYABLE)
                run.waiting_reason = "MODEL_UNAVAILABLE"
                agent_session = self.session.get(AgentSession, run.session_id)
                research = run.checkpoint.get("research")
                if agent_session and research:
                    # The search ran but the answer could not be written: show
                    # the failed state (问题已保留) and do not charge the quota.
                    refund_research_usage(self.session, run.id)
                    text, card = build_card(
                        {
                            **research,
                            "status": (
                                "quota_exceeded"
                                if research.get("status") == "quota_exceeded"
                                else "failed"
                            ),
                        },
                        report=None,
                    )
                    self._append_message(
                        agent_session,
                        role="assistant",
                        content=text,
                        run_id=run.id,
                        content_json=card,
                    )
                elif agent_session:
                    self._append_message(
                        agent_session,
                        role="assistant",
                        content="模型服务暂时不可用，已经完成的草稿会保留，请稍后重试。",
                        run_id=run.id,
                        content_json={"failure_code": "MODEL_UNAVAILABLE"},
                    )
                self._append_step(
                    run,
                    "agent.run.retryable_failure",
                    {"code": type(exc).__name__},
                )
                self.session.commit()
        except Exception as exc:
            self.session.rollback()
            run = self._get_run(run_id)
            if run.status not in {
                RunStatus.COMPLETED,
                RunStatus.CANCELLED,
                RunStatus.AWAITING_APPROVAL,
            }:
                self._fail_run(run, type(exc).__name__, str(exc))
                self.session.commit()
            raise
        self.session.refresh(run)
        return run

    def fail_stalled_runs(self, *, grace: timedelta = timedelta(minutes=10)) -> int:
        """Close runs whose worker died mid-way (deploy, OOM, kill).

        A run left in a working state is never picked up again (process_run
        only resumes RECEIVED/PLANNING), so the user would see "检索中…"
        forever and a reserved search slot would stay taken for the day.
        """

        cutoff = utc_now() - grace
        waiting = TERMINAL_STATUSES | {
            RunStatus.AWAITING_APPROVAL,
            RunStatus.FAILED_RETRYABLE,
        }
        candidates = self.session.exec(
            select(AgentRun)
            .where(col(AgentRun.status).not_in(list(waiting)))
            .where(
                or_(
                    col(AgentRun.deadline_at) < cutoff,
                    col(AgentRun.deadline_at).is_(None)
                    & (col(AgentRun.started_at) < cutoff),
                )
            )
            .limit(200)
        ).all()
        closed = 0
        for run in candidates:
            self._fail_run(run, "RunStalled", "运行中断，已自动结束")
            self.session.commit()
            closed += 1
        return closed

    def _fail_run(self, run: AgentRun, code: str, message: str) -> None:
        """Finish a run as failed: refund its search and tell the user."""

        run.status = RunStatus.FAILED_FINAL
        run.waiting_reason = code
        run.completed_at = utc_now()
        self.session.add(run)
        # Also frees a slot reserved before the research checkpoint was saved.
        refund_research_usage(self.session, run.id)
        research = run.checkpoint.get("research")
        research_session = self.session.get(AgentSession, run.session_id)
        if research and research_session:
            text, card = build_card(
                {
                    **research,
                    "status": (
                        "quota_exceeded"
                        if research.get("status") == "quota_exceeded"
                        else "failed"
                    ),
                },
                report=None,
            )
            self._append_message(
                research_session,
                role="assistant",
                content=text,
                run_id=run.id,
                content_json=card,
            )
        self._append_step(
            run,
            "agent.run.failed",
            {"code": code, "message": message[:500]},
        )

    def _safe_recommendation(self, run: AgentRun, question: str) -> Any:
        """Member suggestions are optional; never lose a finished search to them."""

        try:
            with self.session.begin_nested():
                return recommend_members(
                    self.session, user_id=run.user_id, question=question
                )
        except Exception:
            logger.exception("member recommendation failed for run %s", run.id)
            return None

    def _after_completed(self, run: AgentRun) -> None:
        """Best-effort follow-ups; never change the outcome of the run."""

        run_id = run.id
        user_id = run.user_id
        try:
            if settings.TASK_QUEUE_MODE != "inline":
                # Production: a separate worker job, so the model call for
                # insights never holds the job that answers the user.
                if insights_due(self.session, user_id):
                    self.session.add(
                        OutboxEvent(
                            aggregate_type="user",
                            aggregate_id=user_id,
                            event_type="profile.insights.requested",
                            payload={"run_id": str(run_id)},
                        )
                    )
                    self.session.commit()
                return
            maybe_generate_insights(self.session, user_id=user_id)
        except Exception:
            logger.exception("Profile insight generation failed for run %s", run_id)
            self.session.rollback()

    def _assert_budget(self, run: AgentRun) -> None:
        if run.input_tokens + run.output_tokens >= run.max_total_tokens:
            raise AgentConflictError("Agent token budget exceeded")
        if run.estimated_cost >= run.max_estimated_cost:
            raise AgentConflictError("Agent cost budget exceeded")
        if run.deadline_at and normalize_utc(run.deadline_at) <= utc_now():
            raise AgentConflictError("Agent time budget exceeded")

    def approve(
        self,
        *,
        approval_id: uuid.UUID,
        user_id: uuid.UUID,
        version: int,
        approved: bool,
        reason: str | None,
    ) -> AgentRun:
        approval = self.session.exec(
            select(AgentApproval)
            .where(AgentApproval.id == approval_id)
            .with_for_update()
        ).first()
        if not approval:
            raise AgentNotFoundError("Approval not found")
        run = self._get_run(approval.run_id)
        if run.user_id != user_id:
            raise AgentNotFoundError("Approval not found")
        if approval.status != "PENDING" or approval.version != version:
            raise AgentConflictError("Approval is no longer pending")
        if normalize_utc(approval.expires_at) <= utc_now():
            approval.status = "EXPIRED"
            approval.version += 1
            self.session.add(approval)
            self.session.commit()
            raise AgentConflictError("Approval expired")
        tool_call = self.session.get(AgentToolCall, approval.tool_call_id)
        if not tool_call or tool_call.arguments_hash != approval.arguments_hash:
            raise AgentConflictError("Approval arguments no longer match")

        approval.status = "APPROVED" if approved else "REJECTED"
        approval.decided_by = user_id
        approval.decision_reason = reason
        approval.decided_at = utc_now()
        approval.version += 1
        self.session.add(approval)

        if not approved:
            tool_call.status = "REJECTED"
            self.session.add(tool_call)
            run.checkpoint = {
                **run.checkpoint,
                "last_tool_result": {
                    "ok": False,
                    "code": "APPROVAL_REJECTED",
                    "data": {},
                    "model_visible_summary": "用户拒绝了该操作。",
                    "retryable": False,
                },
            }
            self._transition(run, RunStatus.PLANNING)
            self.session.commit()
            return self.process_run(run.id)

        self._transition(run, RunStatus.TOOL_EXECUTING)
        result = self._execute_tool_call(run, tool_call)
        run.checkpoint = {
            **run.checkpoint,
            "last_tool_result": result.model_dump(mode="json"),
            "pending_tool_call_id": None,
        }
        run.waiting_reason = None
        self._transition(run, RunStatus.OBSERVING)
        self._transition(run, RunStatus.PLANNING)
        self.session.commit()
        return self.process_run(run.id)

    def approve_memory_proposal(
        self, *, proposal_id: uuid.UUID, user_id: uuid.UUID, approved: bool
    ) -> MemoryProposal:
        proposal = self.session.get(MemoryProposal, proposal_id)
        if not proposal or proposal.owner_id != user_id:
            raise AgentNotFoundError("Memory proposal not found")
        if proposal.status != "PENDING":
            raise AgentConflictError("Memory proposal is no longer pending")
        if approved and proposal.proposal_type == "PROFILE_PATCH":
            profile = self.session.exec(
                select(Profile).where(Profile.owner_id == user_id)
            ).first()
            if not profile:
                profile = Profile(owner_id=user_id)
            try:
                apply_profile_proposal(profile, dict(proposal.content))
            except (ValidationError, ValueError) as exc:
                raise AgentConflictError(f"Profile proposal is invalid: {exc}") from exc
            profile.version += 1
            profile.updated_at = utc_now()
            self.session.add(profile)
            from app.persona.service import sync_public_profile_from_persona

            sync_public_profile_from_persona(
                self.session, user_id, profile, dict(proposal.content)
            )
        try:
            decide_memory_proposal(
                self.session,
                proposal=proposal,
                owner_id=user_id,
                approved=approved,
            )
        except MemoryError as exc:
            raise AgentConflictError(exc.message) from exc
        self.session.refresh(proposal)
        if approved and proposal.proposal_type == "PROFILE_PATCH":
            try:
                from app.community.skills_service import (
                    notify_feishu_profile_card_updated,
                )

                notify_feishu_profile_card_updated(
                    self.session, user_id=user_id, profile=profile
                )
            except Exception:
                pass
        return proposal

    def cancel_run(self, *, run_id: uuid.UUID, user_id: uuid.UUID) -> AgentRun:
        run = self._get_run(run_id)
        if run.user_id != user_id:
            raise AgentNotFoundError("Agent run not found")
        if run.status in {
            RunStatus.COMPLETED,
            RunStatus.FAILED_FINAL,
            RunStatus.CANCELLED,
        }:
            return run
        self._transition(run, RunStatus.CANCELLED)
        run.completed_at = utc_now()
        self.session.commit()
        self.session.refresh(run)
        return run

    def retry_run(self, *, run_id: uuid.UUID, user_id: uuid.UUID) -> AgentRun:
        statement = select(AgentRun).where(AgentRun.id == run_id)
        if self.session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        run = self.session.exec(statement).first()
        if run is None or run.user_id != user_id:
            raise AgentNotFoundError("Agent run not found")
        if run.status != RunStatus.FAILED_RETRYABLE:
            raise AgentConflictError("Agent run is not retryable")
        run.deadline_at = utc_now() + timedelta(
            seconds=settings.AGENT_RUN_TIMEOUT_SECONDS
        )
        run.waiting_reason = None
        self._transition(run, RunStatus.CONTEXT_BUILDING)
        self._transition(run, RunStatus.PLANNING)
        self.session.commit()
        self.session.refresh(run)
        return run

    def retry_dispatch_failed(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID, version: int
    ) -> None:
        statement = select(AgentRun).where(AgentRun.id == run_id)
        if self.session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        self.session.expire_all()
        run = self.session.exec(statement).first()
        if (
            run
            and run.user_id == user_id
            and run.status == RunStatus.PLANNING
            and run.version == version
        ):
            self._transition(run, RunStatus.FAILED_RETRYABLE)
            run.waiting_reason = "QUEUE_UNAVAILABLE"
            self.session.commit()

    def _handle_tool_decision(self, run: AgentRun, decision: ToolCallDecision) -> bool:
        self._transition(run, RunStatus.TOOL_VALIDATING)
        allowed_tool_names = {
            item["function"]["name"] for item in self._tool_schemas_for_run(run)
        }
        self.guardrails.validate_tool_decision(
            decision,
            self.registry,
            allowed_tool_names=allowed_tool_names,
        )
        tool = self.registry.get(decision.tool_name)
        try:
            arguments = tool.args_model.model_validate(decision.arguments)
        except ValidationError as exc:
            self.checkpoints.save(
                run,
                {
                    **run.checkpoint,
                    "last_tool_result": {
                        "ok": False,
                        "code": "TOOL_ARGUMENT_VALIDATION_FAILED",
                        "data": {},
                        "model_visible_summary": str(exc),
                        "retryable": True,
                    },
                },
            )
            self._transition(run, RunStatus.PLANNING)
            return False

        argument_data = arguments.model_dump(mode="json")
        argument_hash = canonical_hash(argument_data)
        # The model sometimes asks for the very same call twice in one run
        # (e.g. get_my_profile again after reading it). The (run, key) pair is
        # unique, so hand back the earlier result instead of inserting a
        # duplicate row and failing the whole run.
        previous = self.session.exec(
            select(AgentToolCall).where(
                AgentToolCall.run_id == run.id,
                AgentToolCall.idempotency_key == f"{tool.name}:{argument_hash}",
            )
        ).first()
        if previous is not None:
            earlier = dict(previous.result or {})
            self.checkpoints.save(
                run,
                {
                    **run.checkpoint,
                    "last_tool_result": {
                        "ok": bool(earlier.get("ok", previous.status == "SUCCEEDED")),
                        "code": "DUPLICATE_TOOL_CALL",
                        "data": earlier.get("data", {}),
                        "model_visible_summary": (
                            "这个工具已经用同样的参数调用过，结果如下，请直接用它回答用户，"
                            "不要再调用："
                            + str(earlier.get("model_visible_summary", ""))
                        ),
                        "retryable": False,
                    },
                },
            )
            self._transition(run, RunStatus.PLANNING)
            return False
        tool_call = AgentToolCall(
            run_id=run.id,
            step_no=run.current_step_no + 1,
            tool_name=tool.name,
            tool_version=tool.version,
            risk_level=tool.risk_level,
            arguments=argument_data,
            arguments_hash=argument_hash,
            permission_snapshot={"user_id": str(run.user_id), "scope": "self"},
            idempotency_key=f"{tool.name}:{argument_hash}",
        )
        run.tool_calls += 1
        self.session.add(tool_call)
        self.session.add(run)
        self.session.flush()
        self._append_step(
            run,
            "agent.tool.requested",
            {"tool_call_id": str(tool_call.id), "tool": tool.name},
        )

        if tool.risk_level == ToolRisk.R2_SIDE_EFFECT:
            display_summary = tool.approval_summary(arguments)
            if (
                tool.name == "publish_request"
                and run.checkpoint.get("client_context", {}).get("match_after_publish")
                is True
            ):
                display_summary = {
                    **display_summary,
                    "summary": "发布找人需求",
                    "effects": ["确认发布后，自动匹配候选人。"],
                    "match_after_publish": True,
                }
            approval = AgentApproval(
                run_id=run.id,
                tool_call_id=tool_call.id,
                action_type=tool.name.upper(),
                display_summary=display_summary,
                arguments_hash=argument_hash,
                expires_at=utc_now()
                + timedelta(minutes=settings.AGENT_APPROVAL_TTL_MINUTES),
            )
            self.session.add(approval)
            self.session.flush()
            run.checkpoint = {
                **run.checkpoint,
                "pending_tool_call_id": str(tool_call.id),
                "pending_approval_id": str(approval.id),
            }
            run.waiting_reason = "USER_APPROVAL"
            self._transition(run, RunStatus.AWAITING_APPROVAL)
            self._append_step(
                run,
                "agent.approval.required",
                {
                    "approval_id": str(approval.id),
                    "action_type": approval.action_type,
                    "display_summary": approval.display_summary,
                    "expires_at": approval.expires_at.isoformat(),
                    "version": approval.version,
                },
            )
            return True

        self._transition(run, RunStatus.TOOL_EXECUTING)
        result = self._execute_tool_call(run, tool_call)
        run.checkpoint = {
            **run.checkpoint,
            "last_tool_result": result.model_dump(mode="json"),
        }
        if tool.name == "find_people":
            card = dict(result.data.get("people_search") or {})
            self._transition(run, RunStatus.OBSERVING)
            self._respond_and_complete(run, people_reply(card), content_json=card)
            return True
        if tool.name == "web_research":
            research = dict(result.data.get("research") or {})
            run.checkpoint = {**run.checkpoint, "research": research}
            # Reading pages and writing a cited report needs a larger budget
            # than a chat turn, also when the model chose to search on its own.
            run.max_total_tokens = max(
                run.max_total_tokens, settings.AGENT_RESEARCH_MAX_TOTAL_TOKENS
            )
            research_deadline = utc_now() + timedelta(
                seconds=settings.AGENT_RESEARCH_RUN_TIMEOUT_SECONDS
            )
            if (
                not run.deadline_at
                or normalize_utc(run.deadline_at) < research_deadline
            ):
                run.deadline_at = research_deadline
            if research.get("status") == "quota_exceeded" and not self._explicit_search(
                run
            ):
                # A follow-up the model chose to search: answer from what the
                # conversation already has instead of a dead end.
                self._transition(run, RunStatus.OBSERVING)
                self._transition(run, RunStatus.PLANNING)
                return False
            if research.get("status") not in {"completed", "partial"}:
                self._transition(run, RunStatus.OBSERVING)
                text, card = build_card(research, report=None)
                self._respond_and_complete(run, text, content_json=card)
                return True
        self._transition(run, RunStatus.OBSERVING)
        self._transition(run, RunStatus.PLANNING)
        return False

    def _people_search_step(self, run: AgentRun) -> ToolCallDecision | str | None:
        """The deterministic next step of a people-search run, if any.

        A people search shows matching people at once (find_people, read-only).
        Only 「把需求发出去」 creates a draft and asks to publish it, which waits
        for the user's approval like before. None: let the model continue.
        """

        if run.checkpoint.get("intent_type") != IntentType.PEOPLE_SEARCH:
            return None
        observation = run.checkpoint.get("last_tool_result") or {}
        reasons = (run.checkpoint.get("intent") or {}).get("reason_codes") or []
        text = self._last_user_text(run).strip()
        if "EXPLICIT_PUBLISH_REQUEST" in reasons:
            if not observation:
                need = _PUBLISH_PREFIX.sub("", text).strip() or text
                return ToolCallDecision(
                    tool_name="create_request_draft",
                    arguments={
                        "raw_text": need[:10_000],
                        "goal": need[:500],
                        "required_tags": [],
                        "optional_tags": [],
                        "visibility_scope": "PRIVATE",
                    },
                )
            if observation.get("code") == "REQUEST_DRAFT_CREATED":
                data = observation.get("data") or {}
                return ToolCallDecision(
                    tool_name="publish_request",
                    arguments={
                        "request_id": data["request_id"],
                        "expected_version": data["version"],
                    },
                )
            return None
        if observation:
            return None
        understood = understand_query(text)
        run.checkpoint = {
            **run.checkpoint,
            "people_query": {
                key: understood.get(key)
                for key in (
                    "intent_summary", "who", "terms", "too_vague", "source",
                    "latency_ms", "fallback_reason",
                )
            },
        }  # fmt: skip
        if understood.get("tokens"):
            run.input_tokens += int(understood["tokens"])
        if understood["too_vague"]:
            return CLARIFY_REPLY
        return ToolCallDecision(
            tool_name="find_people",
            arguments={
                "query": text[:500],
                "terms": understood["terms"][:16],
                "primary": understood["primary"][:16],
                "intent_summary": understood["intent_summary"][:40],
                "who": understood["who"][:24],
            },
        )

    def _web_research_enabled(self) -> bool:
        if settings.WEB_SEARCH_PROVIDER == "disabled":
            return False
        return settings.WEB_SEARCH_PROVIDER != "bocha" or bool(settings.BOCHA_API_KEY)

    def _explicit_search(self, run: AgentRun) -> bool:
        reasons = (run.checkpoint.get("intent") or {}).get("reason_codes") or []
        return "EXPLICIT_WEB_SEARCH" in reasons

    def _must_search(self, run: AgentRun) -> bool:
        """帮我查 always searches; topical questions search unless they follow
        an existing result card (追问基于已有结果不计次)."""

        if run.checkpoint.get("research"):
            return False
        if run.checkpoint.get("intent_type") != IntentType.WEB_SEARCH:
            return False
        reasons = (run.checkpoint.get("intent") or {}).get("reason_codes") or []
        if "EXPLICIT_WEB_SEARCH" in reasons:
            return True
        return not self._follows_research_card(run)

    def _last_user_text(self, run: AgentRun) -> str:
        message = self.session.exec(
            select(AgentMessage)
            .where(AgentMessage.run_id == run.id, AgentMessage.role == "user")
            .order_by(col(AgentMessage.seq).desc())
        ).first()
        return message.content if message else ""

    _WRITE_TOOLS_AFTER_RESEARCH = frozenset(
        {
            "propose_memory_changes",
            "propose_profile_patch",
            "record_outcome",
            "draft_invitation",
            "send_invitation",
            "create_offer_draft",
            "create_request_draft",
            "publish_request",
            "apply_request_patch",
            "refine_match_preferences",
        }
    )

    def _follows_research_card(self, run: AgentRun) -> bool:
        previous = self.session.exec(
            select(AgentMessage)
            .where(
                AgentMessage.session_id == run.session_id,
                AgentMessage.role == "assistant",
                or_(
                    col(AgentMessage.run_id).is_(None),
                    AgentMessage.run_id != run.id,
                ),
            )
            .order_by(col(AgentMessage.seq).desc())
        ).first()
        return (
            previous is not None
            and (previous.content_json or {}).get("type") == "web_research"
        )

    def _tool_schemas_for_run(self, run: AgentRun) -> list[dict[str, Any]]:
        schemas = self._base_tool_schemas(run)
        if (
            run.checkpoint.get("mode", "CHAT") == "CHAT"
            and run.checkpoint.get("intent_type")
            in {IntentType.CHAT, IntentType.WEB_SEARCH, IntentType.UNCERTAIN}
            and self._follows_research_card(run)
        ):
            # The previous reply quotes untrusted page titles/text. A plain
            # chat follow-up may read and answer, but not write memories,
            # drafts or invitations on the strength of that text; explicit
            # requests (CREATE_REQUEST / PEOPLE_SEARCH intents) are unaffected.
            schemas = [
                item
                for item in schemas
                if item["function"]["name"] not in self._WRITE_TOOLS_AFTER_RESEARCH
            ]
        from app.agent.websearch import websearch_enabled

        if not websearch_enabled():
            schemas = [
                item for item in schemas if item["function"]["name"] != "web_search"
            ]
        if not self._web_research_enabled() or run.checkpoint.get("research"):
            # One charged search per user message at most.
            schemas = [
                item for item in schemas if item["function"]["name"] != "web_research"
            ]
        if run.checkpoint.get("research") or (
            run.checkpoint.get("intent_type") == IntentType.WEB_SEARCH
        ):
            # 检索期间禁用高风险工具: page text is untrusted, so nothing it
            # says may lead to publishing, inviting or writing drafts.
            research_safe = {"web_research", "summarize_conversation"}
            if not run.checkpoint.get("research"):
                # Before any page is read the context is still trusted.
                research_safe |= {"get_my_profile", "search_my_memories"}
            schemas = [
                item for item in schemas if item["function"]["name"] in research_safe
            ]
        return schemas

    def _base_tool_schemas(self, run: AgentRun) -> list[dict[str, Any]]:
        schemas = self.registry.schemas()
        intent_type = run.checkpoint.get("intent_type")
        has_community = bool(run.checkpoint.get("active_community_id"))
        if intent_type == IntentType.PEOPLE_SEARCH and has_community:
            allowed = {
                "find_people",
                "create_request_draft",
                "publish_request",
                "create_people_search_draft",
                "run_people_search",
                "get_match_results",
                "explain_candidate",
                "draft_invitation",
                "send_invitation",
                "refine_match_preferences",
                "apply_request_patch",
            }
            return [item for item in schemas if item["function"]["name"] in allowed]
        if intent_type == IntentType.PEOPLE_SEARCH and not has_community:
            people_tools = {"create_people_search_draft", "run_people_search"}
            return [
                item for item in schemas if item["function"]["name"] not in people_tools
            ]
        if run.checkpoint.get("mode", "CHAT") == "CREATE_REQUEST":
            people_tools = {"create_people_search_draft", "run_people_search"}
            return [
                item for item in schemas if item["function"]["name"] not in people_tools
            ]
        request_tools = {
            "create_request_draft",
            "publish_request",
            "create_people_search_draft",
            "run_people_search",
        }
        return [
            item for item in schemas if item["function"]["name"] not in request_tools
        ]

    def _execute_tool_call(self, run: AgentRun, tool_call: AgentToolCall) -> ToolResult:
        if tool_call.status == "COMPLETED" and tool_call.result:
            return ToolResult.model_validate(tool_call.result)
        tool = self.registry.get(tool_call.tool_name)
        arguments = tool.args_model.model_validate(tool_call.arguments)
        if (
            canonical_hash(arguments.model_dump(mode="json"))
            != tool_call.arguments_hash
        ):
            raise AgentConflictError("Tool-call arguments changed after validation")
        tool_call.status = "RUNNING"
        tool_call.started_at = utc_now()
        self.session.add(tool_call)
        progress = None
        if tool.name == "web_research":
            progress = self._research_progress(run)
            progress("UNDERSTANDING")
        try:
            result = tool.execute(
                ToolContext(
                    session=self.session,
                    user_id=run.user_id,
                    agent_session_id=run.session_id,
                    run_id=run.id,
                    progress=progress,
                ),
                arguments,
            )
        except ToolError as exc:
            raise AgentConflictError(str(exc)) from exc
        tool_call.status = "COMPLETED"
        tool_call.result = result.model_dump(mode="json")
        tool_call.completed_at = utc_now()
        self.session.add(tool_call)
        self._append_step(
            run,
            "agent.tool.completed",
            {
                "tool_call_id": str(tool_call.id),
                "tool": tool.name,
                "code": result.code,
            },
        )
        return result

    def _match_published_request(self, run: AgentRun, request_id: uuid.UUID) -> None:
        # Publication has its own commit. A matcher failure keeps the request open
        # and gives the conversation a retry with the same idempotency key.
        run_id = run.id
        try:
            match, _ = run_matching(
                self.session,
                request_id=request_id,
                owner_id=run.user_id,
                idempotency_key=f"pa-match:{run_id}",
            )
        except Exception:
            logger.exception("Matching failed for published PA request %s", request_id)
            self.session.rollback()
            run = self._get_run(run_id)
            self._respond_and_complete(
                run,
                "需求已发布。",
                content_json={"match_request_id": str(request_id)},
            )
            return
        count = match.candidate_count
        self._respond_and_complete(
            run,
            "需求已发布。",
            content_json={"match_run_id": str(match.id), "match_count": count},
        )

    def _respond_and_complete(
        self, run: AgentRun, message: str, *, content_json: dict[str, Any] | None = None
    ) -> None:
        self._transition(run, RunStatus.RESPONDING)
        agent_session = self.session.get(AgentSession, run.session_id)
        if not agent_session:
            raise AgentNotFoundError("Agent session not found")
        reminder = take_insight_reminder(self.session, run.user_id)
        if reminder:
            content_json = {**(content_json or {}), "insight_reminder": reminder}
        assistant_message = self._append_message(
            agent_session,
            role="assistant",
            content=message,
            run_id=run.id,
            content_json=content_json,
        )
        self._append_step(
            run,
            "agent.message.completed",
            {"message_id": str(assistant_message.id), "content": message},
        )
        self._transition(run, RunStatus.COMPLETED)
        run.completed_at = utc_now()
        run.waiting_reason = None
        self._refresh_session_summary(agent_session)

    def _research_progress(self, run: AgentRun) -> Callable[[str], None]:
        """检索中 card: each stage is committed at once so the SSE stream
        (/agent/runs/{id}/events) shows it while the search is running."""

        from app.research.service import PROGRESS_TEXT

        def publish(stage: str) -> None:
            self._append_step(
                run,
                "agent.research.progress",
                {"stage": stage, "text": PROGRESS_TEXT.get(stage, stage)},
            )
            self.session.commit()

        return publish

    def _transition(self, run: AgentRun, target: RunStatus) -> None:
        ensure_transition(run.status, target)
        run.status = target
        run.version += 1
        self.session.add(run)
        self._append_step(run, "agent.run.status", {"status": target})

    def _append_step(
        self, run: AgentRun, event_type: str, payload: dict[str, Any]
    ) -> AgentStep:
        run.current_step_no += 1
        step = AgentStep(
            run_id=run.id,
            step_no=run.current_step_no,
            event_type=event_type,
            payload=payload,
        )
        self.session.add(run)
        self.session.add(step)
        self.session.flush()
        return step

    def _append_message(
        self,
        agent_session: AgentSession,
        *,
        role: str,
        content: str,
        run_id: uuid.UUID | None,
        client_message_id: uuid.UUID | None = None,
        content_json: dict[str, Any] | None = None,
    ) -> AgentMessage:
        agent_session.last_message_seq += 1
        agent_session.last_active_at = utc_now()
        message = AgentMessage(
            session_id=agent_session.id,
            run_id=run_id,
            client_message_id=client_message_id,
            seq=agent_session.last_message_seq,
            role=role,
            content=content,
            content_json=content_json or {},
        )
        self.session.add(agent_session)
        self.session.add(message)
        self.session.flush()
        return message

    def _refresh_session_summary(self, agent_session: AgentSession) -> None:
        messages = self.session.exec(
            select(AgentMessage)
            .where(AgentMessage.session_id == agent_session.id)
            .order_by(col(AgentMessage.seq).desc())
            .limit(6)
        ).all()
        summary_parts = [
            f"{item.role}: {item.content[:240]}" for item in reversed(messages)
        ]
        agent_session.summary = "\n".join(summary_parts)
        agent_session.summary_version += 1
        self.session.add(agent_session)
        if messages:
            ordered = list(reversed(messages))
            self.session.add(
                AgentSessionSummary(
                    session_id=agent_session.id,
                    owner_id=agent_session.owner_id,
                    version=agent_session.summary_version,
                    from_seq=ordered[0].seq,
                    to_seq=ordered[-1].seq,
                    summary=agent_session.summary,
                    generator_version="deterministic-summary-v1",
                )
            )

    def _conversation_messages(self, session_id: uuid.UUID) -> list[dict[str, str]]:
        messages = self.session.exec(
            select(AgentMessage)
            .where(AgentMessage.session_id == session_id)
            .order_by(col(AgentMessage.seq))
        ).all()
        return [{"role": item.role, "content": item.content} for item in messages]

    def _get_run(self, run_id: uuid.UUID) -> AgentRun:
        run = self.session.get(AgentRun, run_id)
        if not run:
            raise AgentNotFoundError("Agent run not found")
        return run
