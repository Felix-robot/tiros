import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from sqlmodel import Session, select

from app.agent.models import AgentMessage, AgentRun, DemandRequest
from app.agent.schemas import AgentRunCreate, FinalDecision, ToolCallDecision
from app.agent.service import AgentConflictError, AgentNotFoundError, AgentService
from app.agent.tools import ToolError
from app.models import User


class DraftThenUnavailableProvider:
    name = "test"
    model = "draft-then-down"
    unavailable = True

    def decide(
        self,
        *,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        checkpoint: dict[str, Any],
    ) -> ToolCallDecision | FinalDecision:
        del messages, tools
        if checkpoint.get("last_tool_result"):
            if self.unavailable:
                raise ConnectionError("provider unavailable")
            return FinalDecision(message="草稿已保留，可以继续确认发布。")
        return ToolCallDecision(
            tool_name="create_request_draft",
            arguments={
                "raw_text": "寻找数据工程师",
                "goal": "寻找数据工程师",
                "required_tags": ["data"],
                "optional_tags": [],
                "visibility_scope": "PRIVATE",
            },
        )


class InvalidArgumentsThenRecoverProvider:
    name = "test"
    model = "invalid-arguments-then-recover"

    def decide(
        self,
        *,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        checkpoint: dict[str, Any],
    ) -> ToolCallDecision | FinalDecision:
        del messages, tools
        result = checkpoint.get("last_tool_result") or {}
        if result.get("code") == "TOOL_ARGUMENT_VALIDATION_FAILED":
            return FinalDecision(message="请补充有效的需求目标。")
        return ToolCallDecision(
            tool_name="create_request_draft",
            arguments={"raw_text": "缺少 goal"},
        )


class DisallowedRequestProvider:
    name = "test"
    model = "disallowed-request"

    def __init__(self) -> None:
        self.available_tool_names: set[str] = set()

    def decide(
        self,
        *,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        checkpoint: dict[str, Any],
    ) -> ToolCallDecision | FinalDecision:
        del messages, checkpoint
        self.available_tool_names = {item["function"]["name"] for item in tools}
        return ToolCallDecision(
            tool_name="create_request_draft",
            arguments={
                "raw_text": "不应写入的需求",
                "goal": "不应写入的需求",
                "required_tags": [],
                "optional_tags": [],
                "visibility_scope": "PRIVATE",
            },
        )


def test_chat_mode_rejects_model_attempt_to_create_request(db: Session) -> None:
    user = db.exec(select(User).where(User.is_superuser == True)).first()  # noqa: E712
    assert user is not None
    provider = DisallowedRequestProvider()
    service = AgentService(db, provider=provider)
    agent_session = service.create_session(user_id=user.id, title="chat guardrail")
    run = service.create_run(
        agent_session=agent_session,
        user_id=user.id,
        payload=AgentRunCreate.model_validate(
            {
                "message": {
                    "client_message_id": str(uuid.uuid4()),
                    "content": "普通聊天",
                }
            }
        ),
    )

    with pytest.raises(ToolError, match="current interaction mode"):
        service.process_run(run.id)

    db.expire_all()
    persisted = db.get(AgentRun, run.id)
    assert persisted is not None
    assert persisted.status == "FAILED_FINAL"
    assert "create_request_draft" not in provider.available_tool_names
    assert (
        db.exec(
            select(DemandRequest).where(DemandRequest.raw_text == "不应写入的需求")
        ).first()
        is None
    )


def test_model_outage_preserves_completed_draft(db: Session) -> None:
    user = db.exec(select(User).where(User.is_superuser == True)).first()  # noqa: E712
    assert user is not None
    service = AgentService(db, provider=DraftThenUnavailableProvider())
    agent_session = service.create_session(user_id=user.id, title="resilience")
    run = service.create_run(
        agent_session=agent_session,
        user_id=user.id,
        payload=AgentRunCreate.model_validate(
            {
                "mode": "CREATE_REQUEST",
                "message": {
                    "client_message_id": str(uuid.uuid4()),
                    # a service request: people searches no longer draft first
                    "content": "寻找数据服务供应商",
                },
            }
        ),
    )
    completed = service.process_run(run.id)
    assert completed.status == "FAILED_RETRYABLE"
    assert completed.waiting_reason == "MODEL_UNAVAILABLE"
    failure = db.exec(
        select(AgentMessage).where(
            AgentMessage.run_id == run.id,
            AgentMessage.role == "assistant",
        )
    ).one()
    assert failure.content_json["failure_code"] == "MODEL_UNAVAILABLE"
    assert (
        db.exec(
            select(DemandRequest).where(
                DemandRequest.owner_id == user.id,
                DemandRequest.raw_text == "寻找数据工程师",
            )
        )
        .one()
        .status
        == "DRAFT"
    )
    assert db.get(AgentRun, run.id) is not None


def test_retry_resumes_checkpoint_without_recreating_draft(db: Session) -> None:
    user = db.exec(select(User).where(User.is_superuser == True)).first()  # noqa: E712
    assert user is not None
    provider = DraftThenUnavailableProvider()
    service = AgentService(db, provider=provider)
    agent_session = service.create_session(user_id=user.id, title="retry")
    previous_drafts = {
        draft.id
        for draft in db.exec(
            select(DemandRequest).where(
                DemandRequest.owner_id == user.id,
                DemandRequest.raw_text == "寻找数据工程师",
            )
        ).all()
    }
    run = service.create_run(
        agent_session=agent_session,
        user_id=user.id,
        payload=AgentRunCreate.model_validate(
            {
                "message": {
                    "client_message_id": str(uuid.uuid4()),
                    "content": "寻找数据服务供应商",
                }
            }
        ),
    )
    assert service.process_run(run.id).status == "FAILED_RETRYABLE"
    draft_ids = [
        draft.id
        for draft in db.exec(
            select(DemandRequest).where(
                DemandRequest.owner_id == user.id,
                DemandRequest.raw_text == "寻找数据工程师",
            )
        ).all()
        if draft.id not in previous_drafts
    ]
    assert len(draft_ids) == 1
    with pytest.raises(AgentNotFoundError):
        service.retry_run(run_id=run.id, user_id=uuid.uuid4())
    provider.unavailable = False
    assert service.retry_run(run_id=run.id, user_id=user.id).status == "PLANNING"
    with pytest.raises(AgentConflictError):
        service.retry_run(run_id=run.id, user_id=user.id)
    assert service.process_run(run.id).status == "COMPLETED"
    assert [
        draft.id
        for draft in db.exec(
            select(DemandRequest).where(
                DemandRequest.owner_id == user.id,
                DemandRequest.raw_text == "寻找数据工程师",
            )
        ).all()
        if draft.id not in previous_drafts
    ] == draft_ids


def test_invalid_tool_arguments_are_observed_without_crashing_run(db: Session) -> None:
    user = db.exec(select(User).where(User.is_superuser == True)).first()  # noqa: E712
    assert user is not None
    service = AgentService(db, provider=InvalidArgumentsThenRecoverProvider())
    agent_session = service.create_session(user_id=user.id, title="invalid args")
    run = service.create_run(
        agent_session=agent_session,
        user_id=user.id,
        payload=AgentRunCreate.model_validate(
            {
                "mode": "CREATE_REQUEST",
                "message": {
                    "client_message_id": str(uuid.uuid4()),
                    "content": "创建需求",
                },
            }
        ),
    )

    completed = service.process_run(run.id)

    assert completed.status == "COMPLETED"
    assert completed.model_calls == 2
    assert completed.tool_calls == 0


class RepeatProfileProvider:
    name = "test"
    model = "repeat-profile"

    def __init__(self) -> None:
        self.calls = 0

    def decide(
        self,
        *,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        checkpoint: dict[str, Any],
    ) -> ToolCallDecision | FinalDecision:
        del messages, tools
        self.calls += 1
        result = checkpoint.get("last_tool_result") or {}
        if result.get("code") == "DUPLICATE_TOOL_CALL":
            return FinalDecision(message="我了解你的一些情况。")
        # asks for the same profile twice, as DeepSeek did on 12-12
        return ToolCallDecision(tool_name="get_my_profile", arguments={})


def test_repeated_identical_tool_call_reuses_result(db: Session) -> None:
    user = db.exec(select(User).where(User.is_superuser == True)).first()  # noqa: E712
    assert user is not None
    provider = RepeatProfileProvider()
    service = AgentService(db, provider=provider)
    agent_session = service.create_session(user_id=user.id, title="repeat")
    run = service.create_run(
        agent_session=agent_session,
        user_id=user.id,
        payload=AgentRunCreate.model_validate(
            {
                "message": {
                    "client_message_id": str(uuid.uuid4()),
                    "content": "你了解我吗",
                }
            }
        ),
    )
    service.process_run(run.id)
    db.expire_all()
    persisted = db.get(AgentRun, run.id)
    assert persisted is not None
    assert persisted.status == "COMPLETED"
    assert provider.calls == 3
