import uuid
from typing import NoReturn

from sqlmodel import Session, select

from app.agent.models import OutboxEvent
from app.community.models import CommunityMembership
from app.community.policy import active_membership_for
from app.community.service import CommunityError, ban_member
from app.messaging.models import (
    CommunityMemberMute,
    CommunityMessage,
    ContentReport,
    ModerationAction,
    utc_now,
)
from app.messaging.schemas import ModerationActionCreate, ReportCreate
from app.messaging.service import _append_room_event, _locked_room


class ModerationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise ModerationError(code, message, status_code)


def create_report(
    session: Session,
    *,
    message_id: uuid.UUID,
    reporter_id: uuid.UUID,
    data: ReportCreate,
) -> ContentReport:
    message = session.get(CommunityMessage, message_id)
    if not message or not active_membership_for(
        session, message.community_id, reporter_id
    ):
        _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
    previous = session.exec(
        select(ContentReport).where(
            ContentReport.reporter_id == reporter_id,
            ContentReport.message_id == message_id,
            ContentReport.reason_code == data.reason_code,
        )
    ).first()
    if previous:
        return previous
    report = ContentReport(
        community_id=message.community_id,
        room_id=message.room_id,
        message_id=message.id,
        reporter_id=reporter_id,
        reason_code=data.reason_code,
        details=data.details,
    )
    session.add(report)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="content_report",
            aggregate_id=report.id,
            event_type="message.reported",
            payload={
                "report_id": str(report.id),
                "community_id": str(message.community_id),
                "message_id": str(message.id),
            },
        )
    )
    session.commit()
    session.refresh(report)
    return report


def _moderator(
    session: Session, community_id: uuid.UUID, actor_id: uuid.UUID
) -> CommunityMembership:
    membership = active_membership_for(session, community_id, actor_id)
    if not membership or membership.role not in {"OWNER", "MODERATOR"}:
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    return membership


def _moderatable_target(
    session: Session,
    *,
    community_id: uuid.UUID,
    actor_id: uuid.UUID,
    target_id: uuid.UUID,
) -> CommunityMembership:
    actor = _moderator(session, community_id, actor_id)
    target = active_membership_for(session, community_id, target_id)
    if (
        not target
        or target.role == "OWNER"
        or (actor.role == "MODERATOR" and target.role == "MODERATOR")
    ):
        _fail("MEMBERSHIP_NOT_FOUND", "Membership not found", 404)
    return target


def apply_moderation_action(
    session: Session,
    *,
    community_id: uuid.UUID,
    actor_id: uuid.UUID,
    data: ModerationActionCreate,
) -> ModerationAction:
    _moderator(session, community_id, actor_id)
    target_id = data.target_user_id
    message = None
    if data.message_id:
        message = session.get(CommunityMessage, data.message_id)
        if not message or message.community_id != community_id:
            _fail("MESSAGE_NOT_FOUND", "Message not found", 404)

    if data.action_type == "HIDE_MESSAGE":
        if not message:
            _fail("MESSAGE_REQUIRED", "message_id is required")
        room = _locked_room(session, message.room_id)
        message.moderation_status = "HIDDEN"
        message.version += 1
        session.add(message)
        _append_room_event(
            session,
            room,
            "message.hidden",
            message_id=message.id,
            payload={"message_id": str(message.id), "version": message.version},
        )
    elif data.action_type in {"MUTE", "UNMUTE", "BAN"}:
        if not target_id:
            _fail("TARGET_REQUIRED", "target_user_id is required")
        _moderatable_target(
            session,
            community_id=community_id,
            actor_id=actor_id,
            target_id=target_id,
        )
        if data.action_type == "BAN":
            try:
                ban_member(
                    session,
                    community_id=community_id,
                    target_user_id=target_id,
                    actor_id=actor_id,
                    commit=False,
                )
            except CommunityError as error:
                _fail(error.code, error.message, error.status_code)
        else:
            mute = session.exec(
                select(CommunityMemberMute).where(
                    CommunityMemberMute.community_id == community_id,
                    CommunityMemberMute.user_id == target_id,
                )
            ).first()
            if not mute:
                mute = CommunityMemberMute(
                    community_id=community_id,
                    user_id=target_id,
                    muted_by=actor_id,
                    reason_code=data.reason_code,
                )
            mute.status = "ACTIVE" if data.action_type == "MUTE" else "REVOKED"
            mute.muted_by = actor_id
            mute.reason_code = data.reason_code
            mute.details = data.details
            mute.expires_at = data.expires_at if data.action_type == "MUTE" else None
            mute.updated_at = utc_now()
            session.add(mute)

    action = ModerationAction(
        community_id=community_id,
        actor_id=actor_id,
        target_user_id=target_id,
        message_id=data.message_id,
        action_type=data.action_type,
        reason_code=data.reason_code,
        details=data.details,
    )
    session.add(action)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="moderation_action",
            aggregate_id=action.id,
            event_type="moderation.action.created",
            payload={
                "action_id": str(action.id),
                "community_id": str(community_id),
                "action_type": action.action_type,
                "target_user_id": str(target_id) if target_id else None,
                "message_id": str(data.message_id) if data.message_id else None,
            },
        )
    )
    session.commit()
    session.refresh(action)
    return action
