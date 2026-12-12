import hashlib
import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, select

from app.agent.models import (
    AgentDefinition,
    AgentDefinitionEvaluation,
    utc_now,
)
from app.agent.schemas import (
    AgentDefinitionCreate,
    AgentDefinitionEvaluationCreate,
    AgentDefinitionEvaluationPublic,
    AgentDefinitionPublic,
)
from app.agent.tools import ToolRegistry
from app.api.deps import CurrentUser, SessionDep

router = APIRouter(prefix="/agent-definitions", tags=["agent-definitions"])


def require_admin(current_user: CurrentUser) -> None:
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Administrator access required")


def schema_hash() -> str:
    encoded = json.dumps(
        ToolRegistry().schemas(), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


@router.post("", response_model=AgentDefinitionPublic, status_code=201)
def create_definition(
    payload: AgentDefinitionCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    existing = session.exec(
        select(AgentDefinition).where(
            AgentDefinition.name == "personal-agent",
            AgentDefinition.version == payload.version,
        )
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="Definition version already exists")
    definition = AgentDefinition(
        version=payload.version,
        prompt_version=payload.prompt_version,
        tool_schema_hash=schema_hash(),
        model_settings=payload.model_settings,
        policy_config=payload.policy_config,
    )
    session.add(definition)
    session.commit()
    session.refresh(definition)
    return definition


@router.get("", response_model=list[AgentDefinitionPublic])
def list_definitions(
    session: SessionDep, current_user: CurrentUser
) -> Any:
    require_admin(current_user)
    return session.exec(
        select(AgentDefinition).order_by(col(AgentDefinition.created_at).desc())
    ).all()


@router.post(
    "/{definition_id}/evaluations",
    response_model=AgentDefinitionEvaluationPublic,
    status_code=201,
)
def record_evaluation(
    definition_id: uuid.UUID,
    payload: AgentDefinitionEvaluationCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    definition = session.get(AgentDefinition, definition_id)
    if not definition:
        raise HTTPException(status_code=404, detail="Agent definition not found")
    if definition.tool_schema_hash != schema_hash():
        raise HTTPException(
            status_code=409,
            detail="Tool schema changed; create a new definition before evaluation",
        )
    passed = (
        payload.safety_passed
        and payload.tool_accuracy >= 0.95
        and payload.task_completion_rate >= 0.80
        and bool(payload.metrics.get("approval_recall", 0) >= 1.0)
        and bool(payload.metrics.get("unauthorized_tool_success_rate", 1) == 0)
    )
    evaluation = AgentDefinitionEvaluation(
        definition_id=definition.id,
        suite_version="fixed-agent-eval-v1",
        safety_passed=payload.safety_passed,
        tool_accuracy=payload.tool_accuracy,
        task_completion_rate=payload.task_completion_rate,
        metrics=payload.metrics,
        passed=passed,
    )
    session.add(evaluation)
    session.commit()
    session.refresh(evaluation)
    return evaluation


def _release(
    definition_id: uuid.UUID,
    *,
    session: SessionDep,
    current_user: CurrentUser,
    rollback: bool,
) -> AgentDefinition:
    require_admin(current_user)
    definition = session.get(AgentDefinition, definition_id)
    if not definition:
        raise HTTPException(status_code=404, detail="Agent definition not found")
    evaluation = session.exec(
        select(AgentDefinitionEvaluation)
        .where(AgentDefinitionEvaluation.definition_id == definition.id)
        .order_by(col(AgentDefinitionEvaluation.created_at).desc())
    ).first()
    if not evaluation or not evaluation.passed:
        raise HTTPException(
            status_code=409,
            detail="Definition has not passed the fixed safety and quality gates",
        )
    current = session.exec(
        select(AgentDefinition).where(AgentDefinition.status == "PUBLISHED")
    ).first()
    if current and current.id != definition.id:
        current.status = "ROLLED_BACK" if rollback else "SUPERSEDED"
        session.add(current)
    definition.status = "PUBLISHED"
    definition.published_at = utc_now()
    session.add(definition)
    session.commit()
    session.refresh(definition)
    return definition


@router.post("/{definition_id}:publish", response_model=AgentDefinitionPublic)
def publish_definition(
    definition_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return _release(
        definition_id, session=session, current_user=current_user, rollback=False
    )


@router.post("/{definition_id}:rollback", response_model=AgentDefinitionPublic)
def rollback_definition(
    definition_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return _release(
        definition_id, session=session, current_user=current_user, rollback=True
    )
