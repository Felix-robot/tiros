import uuid
from typing import NoReturn

from fastapi import APIRouter, Header, HTTPException, status

from app.api.deps import CurrentUser, SessionDep
from app.content.service import names_for
from app.core.config import settings
from app.messaging.contacts import (
    ContactError,
    contact_view,
    decide_contact,
    list_contacts,
    open_mutual_contact,
    request_contact,
)
from app.messaging.schemas import ContactPublic, ContactRequestCreate

router = APIRouter(prefix="/contacts", tags=["contacts"])


def fail(error: ContactError) -> NoReturn:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


def version_from_header(value: str | None) -> int:
    if value is None:
        raise HTTPException(status_code=428, detail={
            "code": "IF_MATCH_REQUIRED", "message": "If-Match is required",
        })
    try:
        return int(value.strip('"'))
    except ValueError:
        raise HTTPException(status_code=400, detail={
            "code": "INVALID_ETAG", "message": "If-Match must be a version",
        })


@router.get("", response_model=list[ContactPublic])
def get_contacts(session: SessionDep, current_user: CurrentUser) -> list[ContactPublic]:
    items = list_contacts(session, user_id=current_user.id)
    names = names_for(session, current_user.id, {
        item.recipient_id if item.requester_id == current_user.id else item.requester_id
        for item in items
    })
    return [contact_view(session, item, current_user.id, names) for item in items]


@router.post("/requests", response_model=ContactPublic, status_code=status.HTTP_201_CREATED)
def post_contact_request(
    data: ContactRequestCreate, session: SessionDep, current_user: CurrentUser,
) -> ContactPublic:
    """Kept for old clients (12-12: 联系人 = 互相关注, the app no longer sends
    requests). A request also makes the requester follow the target; accepting
    makes them follow each other."""
    if not settings.CONTACT_REQUESTS_ENABLED:
        raise HTTPException(status_code=404, detail={
            "code": "FEATURE_NOT_AVAILABLE", "message": "添加联系人本期暂未开放",
        })
    try:
        relation = request_contact(session, requester_id=current_user.id, handle=data.handle)
    except ContactError as error:
        fail(error)
    return contact_view(session, relation, current_user.id)


@router.post("/{contact_id}:accept", response_model=ContactPublic)
def post_accept_contact(
    contact_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> ContactPublic:
    try:
        relation = decide_contact(
            session, relation_id=contact_id, actor_id=current_user.id,
            version=version_from_header(if_match), action="accept",
        )
    except ContactError as error:
        fail(error)
    return contact_view(session, relation, current_user.id)


@router.post("/{contact_id}:decline", response_model=ContactPublic)
def post_decline_contact(
    contact_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> ContactPublic:
    try:
        relation = decide_contact(
            session, relation_id=contact_id, actor_id=current_user.id,
            version=version_from_header(if_match), action="decline",
        )
    except ContactError as error:
        fail(error)
    return contact_view(session, relation, current_user.id)


@router.delete("/{contact_id}", response_model=ContactPublic)
def delete_contact(
    contact_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> ContactPublic:
    try:
        relation = decide_contact(
            session, relation_id=contact_id, actor_id=current_user.id,
            version=version_from_header(if_match), action="remove",
        )
    except ContactError as error:
        fail(error)
    return contact_view(session, relation, current_user.id)


@router.post("/mutual/{user_id}", response_model=ContactPublic)
def post_mutual_contact(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> ContactPublic:
    """互相关注的人直接私信: returns the (now accepted) contact with its
    conversation_id. One-way follows get 403 MUTUAL_FOLLOW_REQUIRED."""
    try:
        relation = open_mutual_contact(session, actor_id=current_user.id, peer_id=user_id)
    except ContactError as error:
        fail(error)
    return contact_view(session, relation, current_user.id)
