import uuid
from typing import NoReturn

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.agent.models import Connection, OutboxEvent, UserBlock
from app.content.profiles import PublicProfile
from app.messaging.models import ContactRelation, DirectConversation, utc_now
from app.messaging.schemas import ContactPublic


class ContactError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise ContactError(code, message, status_code)


def _blocked(session: Session, left: uuid.UUID, right: uuid.UUID) -> bool:
    return session.exec(select(UserBlock.id).where(
        ((UserBlock.blocker_id == left) & (UserBlock.blocked_id == right))
        | ((UserBlock.blocker_id == right) & (UserBlock.blocked_id == left))
    )).first() is not None


def contact_view(
    session: Session,
    relation: ContactRelation,
    viewer_id: uuid.UUID,
    names: dict[uuid.UUID, tuple[str, PublicProfile | None]] | None = None,
) -> ContactPublic:
    """``names`` is ``names_for`` over all peers when building a list (one
    query for every name and avatar instead of one per row)."""

    peer_id = relation.recipient_id if relation.requester_id == viewer_id else relation.requester_id
    profile = session.exec(select(PublicProfile).where(PublicProfile.user_id == peer_id)).first()
    from app.content.service import names_for  # noqa: PLC0415

    if names is None or peer_id not in names:
        names = names_for(session, viewer_id, [peer_id])
    peer_name, page = names[peer_id]
    conversation = session.exec(select(DirectConversation).where(
        DirectConversation.contact_id == relation.id
    )).first()
    if conversation is None:
        # A contact made by accepting a connection talks in that
        # connection's conversation.
        conversation = session.exec(select(DirectConversation).join(
            Connection, col(Connection.id) == col(DirectConversation.connection_id)
        ).where(
            Connection.status == "ACCEPTED",
            ((Connection.requester_id == relation.requester_id) & (Connection.recipient_id == relation.recipient_id))
            | ((Connection.requester_id == relation.recipient_id) & (Connection.recipient_id == relation.requester_id)),
        ).order_by(col(DirectConversation.created_at))).first()
    return ContactPublic(
        id=relation.id, peer_id=peer_id,
        peer_handle=profile.handle if profile else "",
        peer_name=peer_name,
        avatar_media_id=page.avatar_media_id if page else None,
        status=relation.status, requester_id=relation.requester_id,
        recipient_id=relation.recipient_id,
        conversation_id=conversation.id if conversation else None,
        version=relation.version, updated_at=relation.updated_at,
    )


def request_contact(session: Session, *, requester_id: uuid.UUID, handle: str) -> ContactRelation:
    profile = session.exec(select(PublicProfile).where(
        PublicProfile.handle == handle.strip().lower(), PublicProfile.visibility == "PUBLIC"
    )).first()
    if profile is None or profile.user_id == requester_id or _blocked(session, requester_id, profile.user_id):
        _fail("CONTACT_TARGET_NOT_FOUND", "Contact target not found", 404)
    low, high = sorted((requester_id, profile.user_id), key=lambda value: value.int)
    existing = session.exec(select(ContactRelation).where(
        ContactRelation.user_low_id == low, ContactRelation.user_high_id == high,
    )).first()
    if existing:
        if existing.status == "PENDING" and existing.requester_id == requester_id:
            return existing
        _fail("CONTACT_REQUEST_EXISTS", "Contact request already exists", 409)
    relation = ContactRelation(
        user_low_id=low, user_high_id=high,
        requester_id=requester_id, recipient_id=profile.user_id,
    )
    session.add(relation)
    session.flush()
    # 12-12: 联系人 = 互相关注; an old client's request is a follow (no extra notice:
    # contact.requested already tells the target).
    from app.content.follows import follow_exists  # noqa: PLC0415
    from app.content.models import Follow  # noqa: PLC0415

    if not follow_exists(session, requester_id, profile.user_id):
        session.add(Follow(follower_id=requester_id, followee_id=profile.user_id))
    session.add(OutboxEvent(
        aggregate_type="contact_relation", aggregate_id=relation.id,
        event_type="contact.requested",
        payload={"requester_id": str(requester_id), "recipient_id": str(profile.user_id)},
    ))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        _fail("CONTACT_REQUEST_EXISTS", "Contact request already exists", 409)
    session.refresh(relation)
    return relation


def ensure_contact(
    session: Session, *, requester_id: uuid.UUID, recipient_id: uuid.UUID
) -> ContactRelation:
    """Both people accepted each other (a connection was accepted): make them
    contacts. Idempotent; a pending, declined or removed relation becomes
    ACCEPTED again. The caller commits. No conversation is added: they already
    talk in the connection's conversation."""
    low, high = sorted((requester_id, recipient_id), key=lambda value: value.int)
    relation = session.exec(select(ContactRelation).where(
        ContactRelation.user_low_id == low, ContactRelation.user_high_id == high,
    )).first()
    if relation is None:
        relation = ContactRelation(
            user_low_id=low, user_high_id=high, requester_id=requester_id,
            recipient_id=recipient_id, status="ACCEPTED",
        )
    elif relation.status != "ACCEPTED":
        relation.status = "ACCEPTED"
        relation.version += 1
        relation.updated_at = utc_now()
    session.add(relation)
    session.flush()
    from app.content.follows import ensure_mutual_follows  # noqa: PLC0415

    ensure_mutual_follows(session, requester_id, recipient_id)
    return relation


def list_contacts(session: Session, *, user_id: uuid.UUID) -> list[ContactRelation]:
    relations = session.exec(select(ContactRelation).where(
        ((ContactRelation.requester_id == user_id) | (ContactRelation.recipient_id == user_id)),
        col(ContactRelation.status).in_(["PENDING", "ACCEPTED"]),
    ).order_by(col(ContactRelation.updated_at).desc())).all()
    return [relation for relation in relations if not _blocked(
        session, relation.requester_id, relation.recipient_id
    )]


def decide_contact(
    session: Session, *, relation_id: uuid.UUID, actor_id: uuid.UUID,
    version: int, action: str,
) -> ContactRelation:
    statement = select(ContactRelation).where(ContactRelation.id == relation_id)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    relation = session.exec(statement).first()
    if relation is None or actor_id not in {relation.requester_id, relation.recipient_id}:
        _fail("CONTACT_NOT_FOUND", "Contact not found", 404)
    if _blocked(session, relation.requester_id, relation.recipient_id):
        _fail("CONTACT_NOT_FOUND", "Contact not found", 404)
    if relation.version != version:
        _fail("CONTACT_VERSION_MISMATCH", "Contact request changed", 412)
    if action in {"accept", "decline"}:
        if relation.status != "PENDING" or relation.recipient_id != actor_id:
            _fail("CONTACT_NOT_FOUND", "Contact request not found", 404)
        relation.status = "ACCEPTED" if action == "accept" else "DECLINED"
    elif action == "remove":
        if relation.status != "ACCEPTED":
            _fail("CONTACT_NOT_FOUND", "Contact not found", 404)
        relation.status = "REMOVED"
    else:
        raise ValueError(action)
    relation.version += 1
    relation.updated_at = utc_now()
    session.add(relation)
    if action == "accept":
        session.add(DirectConversation(contact_id=relation.id))
        # 12-12: 联系人 = 互相关注; an old client accepting a request makes the follows too.
        from app.content.follows import ensure_mutual_follows  # noqa: PLC0415

        ensure_mutual_follows(session, relation.requester_id, relation.recipient_id)
    session.add(OutboxEvent(
        aggregate_type="contact_relation", aggregate_id=relation.id,
        event_type={"accept": "contact.accepted", "decline": "contact.declined", "remove": "contact.removed"}[action],
        payload={"requester_id": str(relation.requester_id), "recipient_id": str(relation.recipient_id)},
    ))
    session.commit()
    session.refresh(relation)
    return relation


def open_mutual_contact(
    session: Session, *, actor_id: uuid.UUID, peer_id: uuid.UUID
) -> ContactRelation:
    """互相关注 = 可以直接私信: when both follow each other, make them contacts
    (no request needed) and make sure they have a conversation. A pending,
    declined or removed relation becomes ACCEPTED again: the follow in both
    directions is the consent, and either side can unfollow or block (the
    conversation stays usable; only opening a new one needs 互相关注). One-way
    follows get 403, blocked pairs 404."""
    from app.content.follows import follow_exists  # noqa: PLC0415
    from app.models import User  # noqa: PLC0415

    peer = session.get(User, peer_id)
    if peer is None or not peer.is_active or peer_id == actor_id or _blocked(session, actor_id, peer_id):
        _fail("CONTACT_TARGET_NOT_FOUND", "Contact target not found", 404)
    # 12-12 CTO: 关注了就能私信（单向也行）; 对方可以屏蔽。
    if not (follow_exists(session, actor_id, peer_id) or follow_exists(session, peer_id, actor_id)):
        _fail("FOLLOW_REQUIRED", "先关注对方就能私信", 403)
    low, high = sorted((actor_id, peer_id), key=lambda value: value.int)
    statement = select(ContactRelation).where(
        ContactRelation.user_low_id == low, ContactRelation.user_high_id == high,
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    relation = session.exec(statement).first()
    if relation is None:
        relation = ContactRelation(
            user_low_id=low, user_high_id=high, requester_id=actor_id,
            recipient_id=peer_id, status="ACCEPTED",
        )
    elif relation.status != "ACCEPTED":
        relation.status = "ACCEPTED"
        relation.version += 1
        relation.updated_at = utc_now()
    session.add(relation)
    session.flush()
    has_conversation = session.exec(select(DirectConversation.id).where(
        DirectConversation.contact_id == relation.id
    )).first() is not None
    if not has_conversation:
        session.add(DirectConversation(contact_id=relation.id))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        relation = session.exec(statement).first()
        if relation is None or relation.status != "ACCEPTED":
            raise
    session.refresh(relation)
    return relation
