import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import col, select

from app.api.deps import CurrentUser, SessionDep, get_current_active_superuser
from app.models import UserAccessLog, UserAccessLogPublic
from app.ops.infrastructure_gates import (
    InfrastructureAssessment,
    InfrastructureEvidence,
    assess_infrastructure,
)

router = APIRouter(prefix="/ops", tags=["operations"])


@router.post("/infrastructure-assessment", response_model=InfrastructureAssessment)
def post_infrastructure_assessment(
    payload: InfrastructureEvidence, current_user: CurrentUser
) -> InfrastructureAssessment:
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Insufficient privileges")
    return assess_infrastructure(payload)


@router.get(
    "/access-log",
    response_model=list[UserAccessLogPublic],
    dependencies=[Depends(get_current_active_superuser)],
)
def list_access_log(
    session: SessionDep,
    user_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[UserAccessLog]:
    """Sign-in log (kept ACCESS_LOG_RETENTION_DAYS days), newest first."""

    statement = select(UserAccessLog)
    if user_id is not None:
        statement = statement.where(UserAccessLog.user_id == user_id)
    return list(
        session.exec(
            statement.order_by(col(UserAccessLog.created_at).desc()).limit(limit)
        ).all()
    )
