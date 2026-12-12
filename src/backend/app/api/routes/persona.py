"""Tiros personal page: three boards, tags, 「Tiros 眼中的 ta」, search quota."""

import uuid
from typing import Any, NoReturn

from fastapi import APIRouter, Header, HTTPException, Response, status

from app.api.deps import CurrentUser, SessionDep
from app.api.routes.communities import expected_version
from app.marketplace.service import get_or_create_profile
from app.persona.insights import (
    InsightError,
    decide_insight,
    delete_insight,
    edit_insight,
    my_insights,
)
from app.persona.models import ProfileInsight
from app.persona.schemas import (
    PersonPagePublic,
    ProfileCardsPublic,
    ProfileCardsUpdate,
    ProfileInsightDecision,
    ProfileInsightEdit,
    ProfileInsightPublic,
    ProfileInsightsMine,
    ProfileTagsPublic,
    ProfileTagsUpdate,
    TagLibraryPublic,
)
from app.persona.service import (
    PersonaError,
    cards_public,
    person_page,
    tags_public,
    update_cards,
    update_tags,
)
from app.persona.tag_library import DIRECTION_TAGS, IDENTITY_TAGS, SKILL_TAGS
from app.research.schemas import (
    WebResearchCard,
    WebResearchCardItem,
    WebSearchQuotaPublic,
)
from app.research.service import quota_status

router = APIRouter(tags=["persona"])


def fail(error: PersonaError | InsightError) -> NoReturn:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


def insight_public(item: ProfileInsight) -> ProfileInsightPublic:
    return ProfileInsightPublic.model_validate(item, from_attributes=True)


@router.get("/profiles/me/cards", response_model=ProfileCardsPublic)
def get_my_cards(session: SessionDep, current_user: CurrentUser) -> ProfileCardsPublic:
    return cards_public(get_or_create_profile(session, current_user.id))


@router.put("/profiles/me/cards", response_model=ProfileCardsPublic)
def put_my_cards(
    payload: ProfileCardsUpdate,
    session: SessionDep,
    current_user: CurrentUser,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> ProfileCardsPublic:
    """Save the three boards (the only way prefilled content takes effect)."""

    try:
        profile = update_cards(
            session,
            owner_id=current_user.id,
            data=payload,
            expected_version=expected_version(if_match),
        )
    except PersonaError as error:
        fail(error)
    response.headers["ETag"] = f'"{profile.version}"'
    return cards_public(profile)


@router.get("/tag-library", response_model=TagLibraryPublic)
def get_tag_library() -> TagLibraryPublic:
    return TagLibraryPublic(
        direction=list(DIRECTION_TAGS),
        skill=list(SKILL_TAGS),
        identity=list(IDENTITY_TAGS),
    )


@router.get("/profiles/me/tags", response_model=ProfileTagsPublic)
def get_my_tags(session: SessionDep, current_user: CurrentUser) -> ProfileTagsPublic:
    return tags_public(get_or_create_profile(session, current_user.id))


@router.put("/profiles/me/tags", response_model=ProfileTagsPublic)
def put_my_tags(
    payload: ProfileTagsUpdate,
    session: SessionDep,
    current_user: CurrentUser,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> ProfileTagsPublic:
    """Preset or custom tags, at most 10; ``featured`` picks the 3 shown."""

    try:
        profile = update_tags(
            session,
            owner_id=current_user.id,
            data=payload,
            expected_version=expected_version(if_match),
        )
    except PersonaError as error:
        fail(error)
    response.headers["ETag"] = f'"{profile.version}"'
    return tags_public(profile)


@router.get("/profiles/me/insights", response_model=ProfileInsightsMine)
def get_my_insights(session: SessionDep, current_user: CurrentUser) -> Any:
    data = my_insights(session, current_user.id)
    data["items"] = [insight_public(item) for item in data["items"]]
    return data


@router.post(
    "/profiles/me/insights/{insight_id}:decide", response_model=ProfileInsightPublic
)
def post_decide_insight(
    insight_id: uuid.UUID,
    payload: ProfileInsightDecision,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> ProfileInsightPublic:
    """确认公开 → PUBLIC；仅自己可见 → PRIVATE；也可选 CONTACTS（仅联系人）。"""

    try:
        item = decide_insight(
            session,
            user_id=current_user.id,
            insight_id=insight_id,
            visibility=payload.visibility,
            expected_version=expected_version(if_match, required=False),
        )
    except InsightError as error:
        fail(error)
    return insight_public(item)


@router.patch("/profiles/me/insights/{insight_id}", response_model=ProfileInsightPublic)
def patch_insight(
    insight_id: uuid.UUID,
    payload: ProfileInsightEdit,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> ProfileInsightPublic:
    try:
        item = edit_insight(
            session,
            user_id=current_user.id,
            insight_id=insight_id,
            text=payload.text,
            visibility=payload.visibility,
            expected_version=expected_version(if_match, required=False),
        )
    except InsightError as error:
        fail(error)
    return insight_public(item)


@router.delete(
    "/profiles/me/insights/{insight_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_insight(
    insight_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Response:
    """删除: never shown again, and the same meaning is not regenerated."""

    try:
        delete_insight(session, user_id=current_user.id, insight_id=insight_id)
    except InsightError as error:
        fail(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/users/{user_id}/page", response_model=PersonPagePublic)
def get_person_page(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """Someone's personal page, filtered by the viewer's relationship."""

    try:
        return person_page(session, viewer_id=current_user.id, target_id=user_id)
    except PersonaError as error:
        fail(error)


@router.get("/web-research/quota", response_model=WebSearchQuotaPublic)
def get_web_research_quota(session: SessionDep, current_user: CurrentUser) -> Any:
    return quota_status(session, current_user.id)


@router.get(
    "/agent/sessions/{session_id}/research-cards",
    response_model=list[WebResearchCardItem],
)
def list_research_cards(
    session_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """Research result cards of one conversation, oldest first.

    The same card is also on the assistant message (``content_json``); this
    typed list lets the client reopen a past report without parsing messages.
    Only the conversation owner can read it (检索历史仅本人可见).
    """

    from sqlmodel import col, select

    from app.agent.models import AgentMessage
    from app.api.routes.agent import owned_session

    owned_session(session, session_id=session_id, user_id=current_user.id)
    rows = session.exec(
        select(AgentMessage)
        .where(
            AgentMessage.session_id == session_id,
            AgentMessage.role == "assistant",
        )
        .order_by(col(AgentMessage.seq))
    ).all()
    return [
        WebResearchCardItem(
            message_id=str(row.id),
            run_id=str(row.run_id) if row.run_id else None,
            seq=row.seq,
            created_at=row.created_at.isoformat(),
            card=WebResearchCard.model_validate(row.content_json),
        )
        for row in rows
        if (row.content_json or {}).get("type") == "web_research"
    ]
