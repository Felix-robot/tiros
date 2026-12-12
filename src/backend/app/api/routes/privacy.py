from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Response
from sqlmodel import SQLModel, select

from app.api.deps import CurrentUser, SessionDep
from app.models import User, get_datetime_utc

router = APIRouter(prefix="/privacy", tags=["privacy"])
InvitationScope = Literal["ANYONE", "SHARED_COMMUNITIES", "NONE"]
# 谁可以查看我的关注和关注者: everyone / mutual follows only / only me. Counts stay public.
FollowsVisibility = Literal["ALL", "MUTUAL", "SELF"]


class PrivacySettingsUpdate(SQLModel):
    tiros_recommendable: bool
    invitation_scope: InvitationScope
    # Optional so older clients that send only the first two fields keep working.
    follows_visibility: FollowsVisibility | None = None
    # 发送已读回执; reciprocal (off also hides other people's receipts from you).
    read_receipts: bool | None = None


class PrivacySettingsView(SQLModel):
    tiros_recommendable: bool
    invitation_scope: InvitationScope
    follows_visibility: FollowsVisibility
    read_receipts: bool = True
    guide_done: bool = False
    version: int


def _view(user: User, response: Response) -> PrivacySettingsView:
    response.headers["ETag"] = f'"{user.privacy_version}"'
    return PrivacySettingsView(
        tiros_recommendable=user.tiros_recommendable,
        invitation_scope=user.invitation_scope,  # type: ignore[arg-type]
        follows_visibility=user.follows_visibility,  # type: ignore[arg-type]
        read_receipts=user.read_receipts,
        guide_done=user.guide_done_at is not None,
        version=user.privacy_version,
    )


@router.get("/me", response_model=PrivacySettingsView)
def get_my_privacy(current_user: CurrentUser, response: Response) -> PrivacySettingsView:
    return _view(current_user, response)


@router.put("/me", response_model=PrivacySettingsView)
def put_my_privacy(data: PrivacySettingsUpdate, current_user: CurrentUser,
                   session: SessionDep, response: Response,
                   if_match: str | None = Header(default=None)) -> PrivacySettingsView:
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    statement = select(User).where(User.id == current_user.id)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    user = session.exec(statement).one()
    if if_match.strip('"') != str(user.privacy_version):
        raise HTTPException(status_code=412, detail={"code": "PRIVACY_VERSION_MISMATCH", "message": "Privacy settings changed"})
    user.tiros_recommendable = data.tiros_recommendable
    user.invitation_scope = data.invitation_scope
    if data.follows_visibility is not None:
        user.follows_visibility = data.follows_visibility
    if data.read_receipts is not None:
        user.read_receipts = data.read_receipts
    user.privacy_version += 1
    session.add(user)
    session.commit()
    session.refresh(user)
    return _view(user, response)


@router.post("/me/guide-done", status_code=204)
def mark_guide_done(current_user: CurrentUser, session: SessionDep) -> Response:
    """新手引导看过了: remembered per account, not per browser."""
    if current_user.guide_done_at is None:
        current_user.guide_done_at = get_datetime_utc()
        session.add(current_user)
        session.commit()
    return Response(status_code=204)
