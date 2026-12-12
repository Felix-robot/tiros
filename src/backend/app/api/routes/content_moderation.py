import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, SQLModel, col, select

from app.agent.models import utc_now
from app.api.deps import CurrentUser, SessionDep, get_current_active_superuser
from app.content.models import Comment, ContentReport, Post
from app.content.service import hidden_author_ids, require_visible_post
from app.core.config import settings
from app.core.ratelimit import rate_limit

router = APIRouter(tags=["content-moderation"])


class ContentReportCreate(SQLModel):
    reason_code: Literal["SPAM", "HARASSMENT", "FRAUD", "ILLEGAL", "OTHER"]
    details: str = Field(default="", max_length=2000)


class ContentReportPublic(SQLModel):
    id: uuid.UUID
    reporter_id: uuid.UUID
    post_id: uuid.UUID | None
    comment_id: uuid.UUID | None
    reason_code: str
    details: str
    status: str
    resolution: str | None
    created_at: datetime
    resolved_at: datetime | None
    version: int


class ContentReportResolution(SQLModel):
    action: Literal["HIDE", "DISMISS"]


def report_view(report: ContentReport) -> ContentReportPublic:
    return ContentReportPublic.model_validate(report)


def report_target(session: SessionDep, current_user: CurrentUser, *,
                  post_id: uuid.UUID | None = None, comment_id: uuid.UUID | None = None) -> uuid.UUID:
    if post_id is not None:
        post = require_visible_post(session, current_user, post_id)
        author_id = post.author_id
    elif comment_id is not None:
        comment = session.get(Comment, comment_id)
        if comment is None or comment.status != "PUBLISHED":
            raise HTTPException(status_code=404, detail={"code": "COMMENT_NOT_FOUND", "message": "Comment not found"})
        require_visible_post(session, current_user, comment.post_id)
        author_id = comment.author_id
        if author_id in hidden_author_ids(session, current_user.id):
            raise HTTPException(status_code=404, detail={"code": "COMMENT_NOT_FOUND", "message": "Comment not found"})
    else:
        raise ValueError("A report target is required")
    if author_id == current_user.id:
        raise HTTPException(status_code=400, detail={"code": "SELF_REPORT_NOT_ALLOWED", "message": "Cannot report your own content"})
    return author_id


def create_report(session: SessionDep, current_user: CurrentUser,
                  data: ContentReportCreate, *, post_id: uuid.UUID | None = None,
                  comment_id: uuid.UUID | None = None) -> ContentReportPublic:
    report_target(session, current_user, post_id=post_id, comment_id=comment_id)
    statement = select(ContentReport).where(
        ContentReport.reporter_id == current_user.id,
        ContentReport.reason_code == data.reason_code,
    )
    statement = statement.where(ContentReport.post_id == post_id) if post_id is not None else statement.where(ContentReport.comment_id == comment_id)
    existing = session.exec(statement).first()
    if existing is not None:
        return report_view(existing)
    report = ContentReport(reporter_id=current_user.id, post_id=post_id,
                           comment_id=comment_id, reason_code=data.reason_code,
                           details=data.details.strip())
    session.add(report)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        replay = session.exec(statement).first()
        if replay is None:
            raise
        return report_view(replay)
    session.refresh(report)
    return report_view(report)


@router.post("/posts/{post_id}/reports", response_model=ContentReportPublic, status_code=status.HTTP_201_CREATED)
def report_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID,
                data: ContentReportCreate) -> ContentReportPublic:
    rate_limit("reports", current_user.id, settings.RATE_LIMIT_REPORTS_PER_USER)
    return create_report(session, current_user, data, post_id=post_id)


@router.post("/comments/{comment_id}/reports", response_model=ContentReportPublic, status_code=status.HTTP_201_CREATED)
def report_comment(session: SessionDep, current_user: CurrentUser, comment_id: uuid.UUID,
                   data: ContentReportCreate) -> ContentReportPublic:
    rate_limit("reports", current_user.id, settings.RATE_LIMIT_REPORTS_PER_USER)
    return create_report(session, current_user, data, comment_id=comment_id)


@router.get("/content-reports/mine", response_model=list[ContentReportPublic])
def list_my_content_reports(session: SessionDep, current_user: CurrentUser,
                            limit: int = Query(default=50, ge=1, le=100)) -> list[ContentReportPublic]:
    """我提交的举报及处理状态（V9「举报记录」）。"""

    reports = session.exec(select(ContentReport).where(ContentReport.reporter_id == current_user.id)
                           .order_by(col(ContentReport.created_at).desc()).limit(limit)).all()
    return [report_view(report) for report in reports]


@router.get("/content-reports", response_model=list[ContentReportPublic],
            dependencies=[Depends(get_current_active_superuser)])
def list_content_reports(session: SessionDep, status_filter: Literal["OPEN", "RESOLVED"] = "OPEN",
                         limit: int = Query(default=100, ge=1, le=100)) -> list[ContentReportPublic]:
    reports = session.exec(select(ContentReport).where(ContentReport.status == status_filter)
                           .order_by(col(ContentReport.created_at).desc()).limit(limit)).all()
    return [report_view(report) for report in reports]


@router.post("/content-reports/{report_id}:resolve", response_model=ContentReportPublic,
             dependencies=[Depends(get_current_active_superuser)])
def resolve_content_report(session: SessionDep, current_user: CurrentUser,
                           report_id: uuid.UUID, data: ContentReportResolution,
                           if_match: str | None = Header(default=None)) -> ContentReportPublic:
    report = session.exec(select(ContentReport).where(ContentReport.id == report_id).with_for_update()).first()
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT_NOT_FOUND", "message": "Report not found"})
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    if if_match.strip('"') != str(report.version):
        raise HTTPException(status_code=412, detail={"code": "REPORT_VERSION_MISMATCH", "message": "Report version changed"})
    if report.status != "OPEN":
        raise HTTPException(status_code=409, detail={"code": "REPORT_ALREADY_RESOLVED", "message": "Report already resolved"})
    if data.action == "HIDE":
        if report.post_id is not None:
            post = session.get(Post, report.post_id)
            if post is not None and post.status == "PUBLISHED":
                post.status = "HIDDEN"
                post.version += 1
                session.add(post)
        elif report.comment_id is not None:
            comment = session.get(Comment, report.comment_id)
            if comment is not None and comment.status == "PUBLISHED":
                comment.status = "HIDDEN"
                session.add(comment)
    report.status = "RESOLVED"
    report.resolution = data.action
    report.resolved_by = current_user.id
    report.resolved_at = utc_now()
    report.version += 1
    session.add(report)
    session.commit()
    session.refresh(report)
    return report_view(report)
