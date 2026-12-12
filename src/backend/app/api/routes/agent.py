import logging
import uuid
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Header,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select
from starlette.concurrency import run_in_threadpool

from app.agent.communication import (
    CommunicationError,
    complete_outcome_followup,
    create_artifact,
    ensure_outcome_followup,
)
from app.agent.memory import MemoryError, explain_memory, propose_memory
from app.agent.models import (
    AgentApproval,
    AgentMessage,
    AgentPreference,
    AgentRun,
    AgentSession,
    AgentStep,
    AssistantArtifact,
    MemoryItem,
    MemoryProposal,
    OutcomeFollowup,
    SearchEmbedding,
    utc_now,
)
from app.agent.quota import check_daily_quota
from app.agent.schemas import (
    AgentApprovalPublic,
    AgentLook,
    AgentMessagePublic,
    AgentPreferencePublic,
    AgentPreferenceUpdate,
    AgentRunCreate,
    AgentRunPublic,
    AgentSessionCreate,
    AgentSessionPublic,
    AgentSessionUpdate,
    ApprovalDecision,
    ArtifactCreate,
    ArtifactPublic,
    MemoryCorrection,
    MemoryExplanation,
    MemoryItemPublic,
    MemoryProposalCreate,
    MemoryProposalPublic,
    OutcomePublic,
    OutcomeUpdate,
)
from app.agent.service import (
    AgentConflictError,
    AgentNotFoundError,
    AgentService,
)
from app.agent.state_machine import TERMINAL_STATUSES, RunStatus
from app.api.deps import CurrentUser, SessionDep
from app.api.sse import Batch, Frame, event_stream_response
from app.core.ai_label import AI_GENERATED, AI_HEADER
from app.core.config import settings
from app.core.db import engine
from app.core.ratelimit import rate_limit
from app.tasks import dispatch_agent_run

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["agent"])


def preference_public(preference: AgentPreference | None) -> AgentPreferencePublic:
    look = AgentLook()
    if preference is not None and preference.agent_look:
        try:
            look = AgentLook.model_validate(preference.agent_look)
        except ValidationError:
            pass  # a stored look from an older list: show the default
    return AgentPreferencePublic(
        communication_style=preference.communication_style if preference else "",
        use_memory=preference.use_memory if preference else True,
        use_public_tags=preference.use_public_tags if preference else True,
        agent_name=preference.agent_name if preference else None,
        agent_look=look,
        version=preference.version if preference else 0,
        updated_at=preference.updated_at if preference else None,
    )


@router.get("/preferences/me", response_model=AgentPreferencePublic)
def get_my_agent_preference(
    response: Response, session: SessionDep, current_user: CurrentUser
) -> AgentPreferencePublic:
    preference = session.get(AgentPreference, current_user.id)
    version = preference.version if preference else 0
    response.headers["ETag"] = f'"{version}"'
    return preference_public(preference)


@router.put("/preferences/me", response_model=AgentPreferencePublic)
def update_my_agent_preference(
    payload: AgentPreferenceUpdate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> AgentPreferencePublic:
    expected_version = _session_version(if_match)
    style = (
        payload.communication_style.strip()
        if payload.communication_style is not None
        else None
    )
    if style is not None and any(ord(char) < 32 and char not in "\n\t" for char in style):
        raise HTTPException(status_code=422, detail={"code": "INVALID_COMMUNICATION_STYLE"})
    statement = select(AgentPreference).where(AgentPreference.owner_id == current_user.id)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    preference = session.exec(statement).first()
    version = preference.version if preference else 0
    if version != expected_version:
        raise HTTPException(status_code=412, detail={"code": "VERSION_CONFLICT"})
    if preference is None:
        preference = AgentPreference(owner_id=current_user.id)
    else:
        preference.version += 1
        preference.updated_at = utc_now()
    if style is not None:
        preference.communication_style = style
    if payload.use_memory is not None:
        preference.use_memory = payload.use_memory
    if payload.use_public_tags is not None:
        preference.use_public_tags = payload.use_public_tags
    if "agent_name" in payload.model_fields_set:
        preference.agent_name = payload.agent_name
    if "agent_look" in payload.model_fields_set:
        preference.agent_look = (
            payload.agent_look.model_dump() if payload.agent_look is not None else None
        )
    session.add(preference)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=412, detail={"code": "VERSION_CONFLICT"})
    response.headers["ETag"] = f'"{preference.version}"'
    return preference_public(preference)


def run_public(run: AgentRun) -> AgentRunPublic:
    return AgentRunPublic(
        id=run.id,
        session_id=run.session_id,
        status=run.status,
        waiting_reason=run.waiting_reason,
        current_step_no=run.current_step_no,
        model_calls=run.model_calls,
        tool_calls=run.tool_calls,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        estimated_cost=run.estimated_cost,
        max_total_tokens=run.max_total_tokens,
        max_estimated_cost=run.max_estimated_cost,
        events_url=f"/api/v1/agent/runs/{run.id}/events",
        created_at=run.started_at,
        completed_at=run.completed_at,
    )


def process_agent_run(run_id: uuid.UUID) -> None:
    with Session(engine) as session:
        try:
            AgentService(session).process_run(run_id)
        except Exception:
            logger.exception("Agent run failed", extra={"run_id": str(run_id)})


def owned_session(
    session: Session, *, session_id: uuid.UUID, user_id: uuid.UUID
) -> AgentSession:
    agent_session = session.get(AgentSession, session_id)
    if not agent_session or agent_session.owner_id != user_id:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return agent_session


def owned_run(session: Session, *, run_id: uuid.UUID, user_id: uuid.UUID) -> AgentRun:
    run = session.get(AgentRun, run_id)
    if not run or run.user_id != user_id:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return run


@router.post(
    "/sessions", response_model=AgentSessionPublic, status_code=status.HTTP_201_CREATED
)
def create_agent_session(
    payload: AgentSessionCreate, session: SessionDep, current_user: CurrentUser
) -> Any:
    return AgentService(session).create_session(
        user_id=current_user.id, title=payload.title
    )


@router.get("/sessions", response_model=list[AgentSessionPublic])
def list_agent_sessions(
    session: SessionDep, current_user: CurrentUser, limit: int = 20
) -> Any:
    limit = min(max(limit, 1), 100)
    return session.exec(
        select(AgentSession)
        .where(AgentSession.owner_id == current_user.id, AgentSession.status == "ACTIVE")
        .order_by(col(AgentSession.last_active_at).desc())
        .limit(limit)
    ).all()


@router.get("/sessions/{session_id}", response_model=AgentSessionPublic)
def get_agent_session(
    session_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    return owned_session(session, session_id=session_id, user_id=current_user.id)


def _session_version(value: str | None) -> int:
    if value is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED"})
    try:
        return int(value.strip().strip('"'))
    except ValueError:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ETAG"})


def _mutable_session(
    session: Session, *, session_id: uuid.UUID, user_id: uuid.UUID
) -> AgentSession:
    statement = select(AgentSession).where(
        AgentSession.id == session_id,
        AgentSession.owner_id == user_id,
        AgentSession.status == "ACTIVE",
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    agent_session = session.exec(statement).first()
    if agent_session is None:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return agent_session


@router.patch("/sessions/{session_id}", response_model=AgentSessionPublic)
def rename_agent_session(
    session_id: uuid.UUID,
    payload: AgentSessionUpdate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> Any:
    agent_session = _mutable_session(session, session_id=session_id, user_id=current_user.id)
    if agent_session.version != _session_version(if_match):
        raise HTTPException(status_code=412, detail={"code": "VERSION_CONFLICT"})
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "TITLE_REQUIRED"})
    agent_session.title = title
    agent_session.version += 1
    session.add(agent_session)
    session.commit()
    session.refresh(agent_session)
    response.headers["ETag"] = f'"{agent_session.version}"'
    return agent_session


@router.post("/sessions/{session_id}:archive", response_model=AgentSessionPublic)
def archive_agent_session(
    session_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> Any:
    agent_session = _mutable_session(session, session_id=session_id, user_id=current_user.id)
    if agent_session.version != _session_version(if_match):
        raise HTTPException(status_code=412, detail={"code": "VERSION_CONFLICT"})
    pending = session.exec(
        select(AgentRun.id).where(
            AgentRun.session_id == session_id,
            col(AgentRun.status).not_in(TERMINAL_STATUSES),
        )
    ).first()
    if pending is not None:
        raise HTTPException(status_code=409, detail={"code": "SESSION_RUN_PENDING"})
    agent_session.status = "ARCHIVED"
    agent_session.version += 1
    session.add(agent_session)
    session.commit()
    session.refresh(agent_session)
    response.headers["ETag"] = f'"{agent_session.version}"'
    return agent_session


@router.get(
    "/sessions/{session_id}/messages",
    response_model=list[AgentMessagePublic],
    dependencies=AI_GENERATED,
)
def list_agent_messages(
    session_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    limit: int = 50,
    before_seq: int | None = None,
) -> Any:
    owned_session(session, session_id=session_id, user_id=current_user.id)
    statement = select(AgentMessage).where(AgentMessage.session_id == session_id)
    if before_seq is not None:
        statement = statement.where(AgentMessage.seq < before_seq)
    return session.exec(
        statement.order_by(col(AgentMessage.seq).desc()).limit(min(limit, 100))
    ).all()[::-1]


def _start_run(
    session: Session,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: AgentRunCreate,
    trace_id: str | None,
) -> AgentRun:
    agent_session = owned_session(session, session_id=session_id, user_id=user_id)
    if agent_session.status != "ACTIVE":
        raise HTTPException(status_code=404, detail="Agent session not found")
    service = AgentService(session)
    replay = service.run_for_message(
        agent_session.id, payload.message.client_message_id
    )
    if replay is not None:
        return replay
    rate_limit("agent_runs", user_id, settings.RATE_LIMIT_AGENT_RUNS_PER_USER)
    check_daily_quota(session, user_id, new_run=True)
    return service.create_run(
        agent_session=agent_session,
        user_id=user_id,
        payload=payload,
        trace_id=trace_id,
    )


@router.post(
    "/sessions/{session_id}/runs",
    response_model=AgentRunPublic,
    dependencies=AI_GENERATED,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_agent_run(
    session_id: uuid.UUID,
    payload: AgentRunCreate,
    background_tasks: BackgroundTasks,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    if idempotency_key and idempotency_key != str(payload.message.client_message_id):
        raise HTTPException(
            status_code=409,
            detail="Idempotency-Key must equal message.client_message_id",
        )
    # Database work runs in a worker thread so the event loop stays free.
    run = await run_in_threadpool(
        _start_run,
        session,
        session_id,
        current_user.id,
        payload,
        request.scope.get("request_id"),
    )
    if run.status == RunStatus.RECEIVED:
        await dispatch_agent_run(
            run_id=run.id,
            background_tasks=background_tasks,
            inline_handler=process_agent_run,
        )
    return run_public(run)


@router.get("/runs/{run_id}", response_model=AgentRunPublic, dependencies=AI_GENERATED)
def get_agent_run(
    run_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
) -> Any:
    run = owned_run(session, run_id=run_id, user_id=current_user.id)
    etag = f'"{run.version}"'
    if if_none_match == etag:
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return run_public(run)


@router.post("/runs/{run_id}:cancel", response_model=AgentRunPublic)
def cancel_agent_run(
    run_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    try:
        return run_public(
            AgentService(session).cancel_run(run_id=run_id, user_id=current_user.id)
        )
    except AgentNotFoundError:
        raise HTTPException(status_code=404, detail="Agent run not found")


def _retry_run(session: Session, run_id: uuid.UUID, user_id: uuid.UUID) -> AgentRun:
    owned_run(session, run_id=run_id, user_id=user_id)
    rate_limit("agent_runs", user_id, settings.RATE_LIMIT_AGENT_RUNS_PER_USER)
    check_daily_quota(session, user_id, new_run=False)
    try:
        return AgentService(session).retry_run(run_id=run_id, user_id=user_id)
    except AgentNotFoundError:
        raise HTTPException(status_code=404, detail="Agent run not found")
    except AgentConflictError:
        raise HTTPException(status_code=409, detail={"code": "RUN_NOT_RETRYABLE"})


def _retry_dispatch_failed(
    session: Session, run_id: uuid.UUID, user_id: uuid.UUID, version: int
) -> None:
    AgentService(session).retry_dispatch_failed(
        run_id=run_id, user_id=user_id, version=version
    )


@router.post(
    "/runs/{run_id}:retry",
    response_model=AgentRunPublic,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_agent_run(
    run_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    run = await run_in_threadpool(_retry_run, session, run_id, current_user.id)
    try:
        await dispatch_agent_run(
            run_id=run.id,
            background_tasks=background_tasks,
            inline_handler=process_agent_run,
            job_id=f"{run.id}:retry:{run.version}",
        )
    except Exception:
        await run_in_threadpool(
            _retry_dispatch_failed, session, run.id, current_user.id, run.version
        )
        logger.exception("Agent retry dispatch failed", extra={"run_id": str(run.id)})
        raise HTTPException(status_code=503, detail={"code": "QUEUE_UNAVAILABLE"})
    return run_public(run)


@router.get("/runs/{run_id}/events")
def stream_agent_run_events(
    run_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    last_event_id: int | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    owned_run(session, run_id=run_id, user_id=current_user.id)
    user_id = current_user.id
    # Give the request's pooled connection back before streaming starts.
    session.close()

    def poll(cursor: int) -> Batch:
        with Session(engine) as event_session:
            # Status first: steps written before it changed are then visible.
            run = event_session.get(AgentRun, run_id)
            steps = event_session.exec(
                select(AgentStep)
                .where(AgentStep.run_id == run_id, AgentStep.step_no > cursor)
                .order_by(col(AgentStep.step_no))
            ).all()
            frames = [
                Frame(id=step.step_no, event=step.event_type, data=step.payload)
                for step in steps
            ]
            done = run is None or (
                run.status in TERMINAL_STATUSES
                # Nothing more happens until the user acts (approve / retry).
                or run.status == RunStatus.AWAITING_APPROVAL
                or run.status == RunStatus.FAILED_RETRYABLE
            )
        return Batch(frames=frames, done=done)

    stream = event_stream_response(
        user_id=user_id, poll=poll, cursor=last_event_id or 0, max_idle_cycles=240
    )
    stream.headers[AI_HEADER] = "1"
    return stream


def decide_approval(
    *,
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    approved: bool,
    session: Session,
    user_id: uuid.UUID,
) -> AgentRunPublic:
    try:
        run = AgentService(session).approve(
            approval_id=approval_id,
            user_id=user_id,
            version=payload.version,
            approved=approved,
            reason=payload.reason,
        )
        return run_public(run)
    except AgentNotFoundError:
        raise HTTPException(status_code=404, detail="Approval not found")
    except AgentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/approvals/{approval_id}", response_model=AgentApprovalPublic)
def get_approval(
    approval_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    approval = session.get(AgentApproval, approval_id)
    if not approval:
        raise HTTPException(status_code=404, detail="Approval not found")
    run = owned_run(session, run_id=approval.run_id, user_id=current_user.id)
    del run
    return approval


@router.post("/approvals/{approval_id}:approve", response_model=AgentRunPublic)
def approve_tool_call(
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return decide_approval(
        approval_id=approval_id,
        payload=payload,
        approved=True,
        session=session,
        user_id=current_user.id,
    )


@router.post("/approvals/{approval_id}:reject", response_model=AgentRunPublic)
def reject_tool_call(
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return decide_approval(
        approval_id=approval_id,
        payload=payload,
        approved=False,
        session=session,
        user_id=current_user.id,
    )


@router.get("/memory-proposals", response_model=list[MemoryProposalPublic])
def list_memory_proposals(
    session: SessionDep, current_user: CurrentUser, status_filter: str = "PENDING"
) -> Any:
    return session.exec(
        select(MemoryProposal)
        .where(
            MemoryProposal.owner_id == current_user.id,
            MemoryProposal.status == status_filter,
        )
        .order_by(col(MemoryProposal.created_at).desc())
    ).all()


@router.post("/memory-proposals", response_model=MemoryProposalPublic, status_code=201)
def create_memory_proposal(
    payload: MemoryProposalCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    try:
        return propose_memory(
            session,
            owner_id=current_user.id,
            **payload.model_dump(),
        )
    except MemoryError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )


@router.post(
    "/memory-proposals/{proposal_id}:approve", response_model=MemoryProposalPublic
)
def approve_memory_proposal(
    proposal_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    try:
        return AgentService(session).approve_memory_proposal(
            proposal_id=proposal_id, user_id=current_user.id, approved=True
        )
    except AgentNotFoundError:
        raise HTTPException(status_code=404, detail="Memory proposal not found")
    except AgentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post(
    "/memory-proposals/{proposal_id}:reject", response_model=MemoryProposalPublic
)
def reject_memory_proposal(
    proposal_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    try:
        return AgentService(session).approve_memory_proposal(
            proposal_id=proposal_id, user_id=current_user.id, approved=False
        )
    except AgentNotFoundError:
        raise HTTPException(status_code=404, detail="Memory proposal not found")
    except AgentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/memories", response_model=list[MemoryItemPublic])
def list_memories(session: SessionDep, current_user: CurrentUser) -> Any:
    return session.exec(
        select(MemoryItem)
        .where(
            MemoryItem.owner_id == current_user.id,
            col(MemoryItem.revoked_at).is_(None),
        )
        .order_by(col(MemoryItem.created_at).desc())
    ).all()


@router.post("/memories/{memory_id}:revoke", response_model=MemoryItemPublic)
def revoke_memory(
    memory_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    memory = session.get(MemoryItem, memory_id)
    if not memory or memory.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Memory not found")
    if memory.revoked_at is None:
        from app.agent.models import utc_now

        memory.revoked_at = utc_now()
        memory.confirmation_status = "REVOKED"
        memory.version += 1
        session.add(memory)
        embeddings = session.exec(
            select(SearchEmbedding).where(
                SearchEmbedding.resource_type == "MEMORY",
                SearchEmbedding.resource_id == memory.id,
            )
        ).all()
        for embedding in embeddings:
            session.delete(embedding)
        session.commit()
        session.refresh(memory)
    return memory


@router.get("/memories/{memory_id}/explanation", response_model=MemoryExplanation)
def get_memory_explanation(
    memory_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    memory = session.get(MemoryItem, memory_id)
    if not memory or memory.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Memory not found")
    return explain_memory(memory)


@router.post(
    "/memories/{memory_id}:correct",
    response_model=MemoryProposalPublic,
    status_code=201,
)
def correct_memory(
    memory_id: uuid.UUID,
    payload: MemoryCorrection,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    memory = session.get(MemoryItem, memory_id)
    if not memory or memory.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Memory not found")
    try:
        return propose_memory(
            session,
            owner_id=current_user.id,
            memory_type=memory.memory_type,
            content=payload.content,
            source_type="MEMORY_CORRECTION",
            source_id=memory.id,
            confidence=1,
            subject_type=memory.subject_type,
            subject_id=memory.subject_id,
            visibility_scope=memory.visibility_scope,
            valid_from=utc_now(),
            valid_until=payload.valid_until,
        )
    except MemoryError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )


@router.post("/assistant-artifacts", response_model=ArtifactPublic, status_code=201)
def post_assistant_artifact(
    payload: ArtifactCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    try:
        return create_artifact(
            session,
            owner_id=current_user.id,
            connection_id=payload.connection_id,
            artifact_type=payload.artifact_type,
            notes=payload.notes,
        )
    except CommunicationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )


@router.get("/assistant-artifacts", response_model=list[ArtifactPublic])
def list_assistant_artifacts(session: SessionDep, current_user: CurrentUser) -> Any:
    return session.exec(
        select(AssistantArtifact)
        .where(AssistantArtifact.owner_id == current_user.id)
        .order_by(col(AssistantArtifact.created_at).desc())
    ).all()


@router.post(
    "/connections/{connection_id}/outcome-followup",
    response_model=OutcomePublic,
    status_code=201,
)
def create_outcome_followup(
    connection_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    try:
        return ensure_outcome_followup(
            session, connection_id=connection_id, owner_id=current_user.id
        )
    except CommunicationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )


@router.patch("/outcome-followups/{followup_id}", response_model=OutcomePublic)
def update_outcome_followup(
    followup_id: uuid.UUID,
    payload: OutcomeUpdate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    followup = session.get(OutcomeFollowup, followup_id)
    if not followup or followup.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Outcome followup not found")
    try:
        return complete_outcome_followup(
            session,
            followup=followup,
            owner_id=current_user.id,
            outcome=payload.outcome,
            notes=payload.notes,
        )
    except CommunicationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )
