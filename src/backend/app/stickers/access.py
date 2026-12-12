"""Who may load a sticker picture (media with purpose STICKER).

The same rule as a chat image, widened to every message the sticker was sent in: the owner, anyone who saved it,
and anyone who can read one of those messages (group: active member who can read that part of the history and
has not blocked the sender; direct: a participant of a conversation that is still open).
"""

import uuid

from sqlmodel import Session, col, select

from app.community.models import Community, CommunityMembership
from app.community.policy import can_read_history
from app.content.media import MediaObject
from app.content.models import Comment
from app.content.service import hidden_author_ids, require_visible_post
from app.messaging.models import CommunityMessage, CommunityRoom, DirectMessage
from app.messaging.service import MessagingError, _conversation_for_participant
from app.models import User
from app.stickers.models import ContentSticker, MessageSticker, UserSticker

# Messages / conversations looked at per check (the newest first).
DIRECT_CHECK_LIMIT = 50


def sticker_media_visible(session: Session, user_id: uuid.UUID, media: MediaObject) -> bool:
    if media.owner_id == user_id:
        return True
    if session.exec(select(UserSticker.id).where(
        UserSticker.user_id == user_id, UserSticker.media_id == media.id
    )).first() is not None:
        return True
    hidden = hidden_author_ids(session, user_id)
    group_rows = session.exec(
        select(CommunityMessage, CommunityMembership, Community)
        .join(MessageSticker, col(MessageSticker.community_message_id) == col(CommunityMessage.id))
        .join(CommunityMembership, (col(CommunityMembership.community_id) == col(CommunityMessage.community_id))
              & (col(CommunityMembership.user_id) == user_id) & (col(CommunityMembership.status) == "ACTIVE"))
        .join(Community, col(Community.id) == col(CommunityMessage.community_id))
        .join(CommunityRoom, col(CommunityRoom.id) == col(CommunityMessage.room_id))
        .where(MessageSticker.media_id == media.id, col(CommunityMessage.deleted_at).is_(None),
               CommunityMessage.moderation_status == "VISIBLE", Community.status == "ACTIVE",
               CommunityRoom.status == "ACTIVE")
        .order_by(col(CommunityMessage.created_at).desc())
        .limit(DIRECT_CHECK_LIMIT)
    ).all()
    for message, membership, community in group_rows:
        if message.sender_id not in hidden and can_read_history(community, membership, message.created_at):
            return True
    conversation_ids = session.exec(
        select(DirectMessage.conversation_id)
        .join(MessageSticker, col(MessageSticker.direct_message_id) == col(DirectMessage.id))
        .where(MessageSticker.media_id == media.id, col(DirectMessage.deleted_at).is_(None))
        .distinct()
        .limit(DIRECT_CHECK_LIMIT)
    ).all()
    for conversation_id in conversation_ids:
        try:
            _conversation_for_participant(session, conversation_id, user_id)
        except MessagingError:
            continue
        return True
    if _visible_in_content(session, user_id, media.id, hidden):
        return True
    return False


def _visible_in_content(session: Session, user_id: uuid.UUID, media_id: uuid.UUID, hidden: set[uuid.UUID]) -> bool:
    """Posts and comments the sticker is in: visible if one of them is (the post's own rules)."""
    from fastapi import HTTPException

    rows = session.exec(
        select(ContentSticker).where(ContentSticker.media_id == media_id)
        .order_by(col(ContentSticker.created_at).desc()).limit(DIRECT_CHECK_LIMIT)
    ).all()
    viewer = session.get(User, user_id)
    if viewer is None:
        return False
    for row in rows:
        post_id = row.post_id
        if row.comment_id is not None:
            comment = session.get(Comment, row.comment_id)
            if comment is None or comment.status != "PUBLISHED" or comment.author_id in hidden:
                continue
            post_id = comment.post_id
        if post_id is None:
            continue
        try:
            require_visible_post(session, viewer, post_id)
        except HTTPException:
            continue
        return True
    return False
