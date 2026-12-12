import asyncio
import uuid
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from sqlmodel import Session, col, select

from app.agent.models import Connection, Offer, OutboxEvent, SearchEmbedding, utc_now
from app.agent.service import AgentService
from app.community.models import (
    Community,
    CommunityJoinRequest,
    CommunityMemberSetting,
    CommunityMembership,
    CommunityProfileProjection,
)
from app.community.policy import can_read_history
from app.community.profiles import (
    delete_projection_embeddings,
    ensure_projection_embedding,
)
from app.content.models import Comment, Follow, Post
from app.content.service import hidden_author_ids
from app.core.config import settings
from app.core.db import engine
from app.messaging.models import (
    CommunityMessage,
    ContactRelation,
    DirectConversation,
    DirectMessage,
)
from app.notifications.models import NotificationPreference, UserNotification
from app.search.providers import search_providers
from app.search.service import ensure_offer_embeddings

# Job bodies are synchronous (SQLModel sessions, blocking HTTP to the model
# and to Bocha). They run in a thread so one long search does not freeze the
# event loop, the other jobs (max_jobs) and the outbox cron.


def _process_agent_run(run_id: str) -> None:
    with Session(engine) as session:
        AgentService(session).process_run(uuid.UUID(run_id))


async def process_agent_run_job(ctx: dict[str, Any], run_id: str) -> None:
    del ctx
    await asyncio.to_thread(_process_agent_run, run_id)


def _fail_stalled_runs() -> int:
    with Session(engine) as session:
        return AgentService(session).fail_stalled_runs()


async def fail_stalled_runs_job(ctx: dict[str, Any]) -> None:
    """Close runs whose worker died mid-way and free their search slot."""

    del ctx
    await asyncio.to_thread(_fail_stalled_runs)


def handle_outbox_event(session: Session, event: OutboxEvent) -> None:
    """Dispatch a persisted domain event to its deterministic local consumer."""
    known_events = {
        "REQUEST_CREATED",
        "REQUEST_CHANGED",
        "REQUEST_PUBLISHED",
        "REQUEST_OPEN",
        "REQUEST_PAUSED",
        "REQUEST_FULFILLED",
        "REQUEST_CANCELLED",
        "OFFER_CREATED",
        "OFFER_CHANGED",
        "OFFER_ACTIVE",
        "OFFER_PAUSED",
        "INVITATION_SENT",
        "community.created",
        "community.updated",
        "community.brief.updated",
        "direct_message.deleted",
        "community.archived",
        "community.invite.created",
        "community.invite.revoked",
        "community.membership.joined",
        "community.membership.left",
        "community.membership.banned",
        "community.membership.role_changed",
        "people_search.opened",
        "room.created",
        "message.created",
        "message.edited",
        "message.deleted",
        "message.reported",
        "moderation.action.created",
        "delegation.created",
        "delegation.round.completed",
        "conversation.created",
        "direct_message.created",
        "introduction.accepted",
        "introduction.declined",
        "profile.cards.updated",
        "profile.tags.updated",
        "profile.insights.generated",
    }
    if event.aggregate_type == "community_join_request" and event.event_type in {
        "community.join_requested",
        "community.join_approved",
        "community.join_rejected",
    }:
        request = session.get(CommunityJoinRequest, event.aggregate_id)
        community = session.get(Community, request.community_id) if request else None
        if request is None or community is None:
            raise ValueError(f"Join request target missing for {event.id}")
        join_recipient_id = (
            community.owner_id
            if event.event_type == "community.join_requested"
            else request.user_id
        )
        preference = session.exec(
            select(NotificationPreference).where(
                NotificationPreference.user_id == join_recipient_id,
                NotificationPreference.event_type == event.event_type,
            )
        ).first()
        if preference is None or preference.enabled:
            existing = session.exec(
                select(UserNotification).where(
                    UserNotification.event_id == event.id,
                    UserNotification.user_id == join_recipient_id,
                )
            ).first()
            if existing is None:
                session.add(
                    UserNotification(
                        event_id=event.id,
                        user_id=join_recipient_id,
                        event_type=event.event_type,
                        resource_id=request.id,
                    )
                )
        return
    if event.aggregate_type == "contact_relation" and event.event_type in {
        "contact.requested",
        "contact.accepted",
        "contact.declined",
        "contact.removed",
    }:
        relation = session.get(ContactRelation, event.aggregate_id)
        if relation is None:
            raise ValueError(f"Contact target missing for {event.id}")
        recipient = (
            relation.recipient_id
            if event.event_type == "contact.requested"
            else relation.requester_id
        )
        preference = session.exec(
            select(NotificationPreference).where(
                NotificationPreference.user_id == recipient,
                NotificationPreference.event_type == event.event_type,
            )
        ).first()
        if preference is None or preference.enabled:
            existing = session.exec(
                select(UserNotification).where(
                    UserNotification.event_id == event.id,
                    UserNotification.user_id == recipient,
                )
            ).first()
            if existing is None:
                session.add(
                    UserNotification(
                        event_id=event.id,
                        user_id=recipient,
                        event_type=event.event_type,
                        resource_id=relation.id,
                    )
                )
        return
    if event.aggregate_type == "user_follow" and event.event_type == "user.followed":
        follow = session.get(Follow, event.aggregate_id)
        if follow is None:
            return  # unfollowed (or removed by a block) before delivery
        followee_id, follower_id = follow.followee_id, follow.follower_id
        if follower_id in hidden_author_ids(session, followee_id):
            return
        preference = session.exec(
            select(NotificationPreference).where(
                NotificationPreference.user_id == followee_id,
                NotificationPreference.event_type == event.event_type,
            )
        ).first()
        if preference is not None and not preference.enabled:
            return
        # One notice per follower: unfollow/refollow toggling must not spam the followee.
        existing = session.exec(
            select(UserNotification).where(
                UserNotification.user_id == followee_id,
                UserNotification.event_type == event.event_type,
                UserNotification.resource_id == follower_id,
            )
        ).first()
        if existing is None:
            session.add(
                UserNotification(
                    event_id=event.id,
                    user_id=followee_id,
                    event_type=event.event_type,
                    resource_id=follower_id,
                )
            )
        return
    if (
        event.aggregate_type == "community_message"
        and event.event_type == "message.created"
    ):
        group_message = session.get(CommunityMessage, event.aggregate_id)
        community = (
            session.get(Community, group_message.community_id)
            if group_message
            else None
        )
        if group_message is None or community is None:
            raise ValueError(f"Group message target missing for {event.id}")
        if (
            group_message.deleted_at is not None
            or group_message.moderation_status != "VISIBLE"
            or community.status != "ACTIVE"
        ):
            return
        memberships = session.exec(
            select(CommunityMembership).where(
                CommunityMembership.community_id == community.id,
                CommunityMembership.status == "ACTIVE",
                CommunityMembership.user_id != group_message.sender_id,
            )
        ).all()
        if not memberships:
            return
        recipient_ids = [membership.user_id for membership in memberships]
        blocked = hidden_author_ids(session, group_message.sender_id)
        settings_by_user = {
            setting.user_id: setting
            for setting in session.exec(
                select(CommunityMemberSetting).where(
                    CommunityMemberSetting.community_id == community.id,
                    col(CommunityMemberSetting.user_id).in_(recipient_ids),
                )
            ).all()
        }
        disabled = set(
            session.exec(
                select(NotificationPreference.user_id).where(
                    col(NotificationPreference.user_id).in_(recipient_ids),
                    NotificationPreference.event_type == event.event_type,
                    col(NotificationPreference.enabled).is_(False),
                )
            ).all()
        )
        existing_recipient_ids = set(
            session.exec(
                select(UserNotification.user_id).where(
                    UserNotification.event_id == event.id,
                )
            ).all()
        )
        for membership in memberships:
            if not can_read_history(community, membership, group_message.created_at):
                continue
            if membership.user_id in blocked or membership.user_id in disabled:
                continue
            member_setting = settings_by_user.get(membership.user_id)
            mute_mode = member_setting.mute_mode if member_setting else "NONE"
            if mute_mode == "SILENT":
                continue
            if (
                mute_mode == "IMPORTANT"
                and "@所有人" not in group_message.content
                and not (
                    member_setting
                    and member_setting.nickname
                    and f"@{member_setting.nickname}" in group_message.content
                )
            ):
                continue
            if membership.user_id not in existing_recipient_ids:
                session.add(
                    UserNotification(
                        event_id=event.id,
                        user_id=membership.user_id,
                        event_type=event.event_type,
                        resource_id=community.id,
                    )
                )
        return
    if event.aggregate_type in {
        "connection",
        "direct_message",
    } and event.event_type in {
        "INVITATION_SENT",
        "introduction.accepted",
        "direct_message.created",
    }:
        recipient_id: uuid.UUID | None = None
        resource_id = event.aggregate_id
        if event.event_type == "INVITATION_SENT":
            connection = session.get(Connection, resource_id)
            if connection:
                recipient_id = connection.recipient_id
        elif event.event_type == "introduction.accepted":
            connection = session.get(Connection, resource_id)
            if connection:
                recipient_id = connection.requester_id
        else:
            message = session.get(DirectMessage, resource_id)
            if message:
                conversation = session.get(DirectConversation, message.conversation_id)
                connection = (
                    session.get(Connection, conversation.connection_id)
                    if conversation and conversation.connection_id
                    else None
                )
                contact = (
                    session.get(ContactRelation, conversation.contact_id)
                    if conversation and conversation.contact_id
                    else None
                )
                if connection:
                    recipient_id = (
                        connection.recipient_id
                        if message.sender_id == connection.requester_id
                        else connection.requester_id
                    )
                elif contact:
                    recipient_id = (
                        contact.recipient_id
                        if message.sender_id == contact.requester_id
                        else contact.requester_id
                    )
        if recipient_id is None:
            raise ValueError(f"Notification target missing for {event.id}")
        preference = session.exec(
            select(NotificationPreference).where(
                NotificationPreference.user_id == recipient_id,
                NotificationPreference.event_type == event.event_type,
            )
        ).first()
        if preference is None or preference.enabled:
            existing = session.exec(
                select(UserNotification).where(
                    UserNotification.event_id == event.id,
                    UserNotification.user_id == recipient_id,
                )
            ).first()
            if existing is None:
                session.add(
                    UserNotification(
                        event_id=event.id,
                        user_id=recipient_id,
                        event_type=event.event_type,
                        resource_id=resource_id,
                    )
                )
        return
    if event.aggregate_type == "content_comment" and event.event_type in {
        "post.commented",
        "post.replied",
    }:
        comment = session.get(Comment, event.aggregate_id)
        if comment is None:
            raise ValueError(f"Comment missing for {event.id}")
        post = session.get(Post, comment.post_id)
        if post is None:
            raise ValueError(f"Post missing for {event.id}")
        if comment.status != "PUBLISHED" or post.status != "PUBLISHED":
            return
        recipients = {post.author_id}
        if comment.parent_id is not None:
            parent = session.get(Comment, comment.parent_id)
            if parent is not None and parent.status == "PUBLISHED":
                recipients.add(parent.author_id)
        recipients.discard(comment.author_id)
        for recipient_id in recipients:
            if comment.author_id in hidden_author_ids(session, recipient_id):
                continue
            preference = session.exec(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == recipient_id,
                    NotificationPreference.event_type == event.event_type,
                )
            ).first()
            if preference is not None and not preference.enabled:
                continue
            existing = session.exec(
                select(UserNotification).where(
                    UserNotification.event_id == event.id,
                    UserNotification.user_id == recipient_id,
                )
            ).first()
            if existing is None:
                session.add(
                    UserNotification(
                        event_id=event.id,
                        user_id=recipient_id,
                        event_type=event.event_type,
                        resource_id=post.id,
                    )
                )
        return
    if event.event_type in {"OFFER_CREATED", "OFFER_CHANGED", "OFFER_ACTIVE"}:
        offer = session.get(Offer, event.aggregate_id)
        if offer and offer.status == "ACTIVE":
            embedding_provider, _ = search_providers()
            ensure_offer_embeddings(session, [offer], provider=embedding_provider)
        return
    if event.event_type == "OFFER_PAUSED":
        embeddings = session.exec(
            select(SearchEmbedding).where(
                SearchEmbedding.resource_type == "OFFER",
                SearchEmbedding.resource_id == event.aggregate_id,
            )
        ).all()
        for embedding in embeddings:
            session.delete(embedding)
        return
    if event.event_type == "community.profile.published":
        projection = session.get(CommunityProfileProjection, event.aggregate_id)
        if projection and projection.status == "PUBLISHED":
            embedding_provider, _ = search_providers()
            ensure_projection_embedding(
                session, projection, provider=embedding_provider
            )
        return
    if event.event_type == "community.profile.revoked":
        delete_projection_embeddings(session, event.aggregate_id)
        return
    if event.event_type == "profile.insights.generated":
        # 「Tiro 眼中的你」有待确认条目：进通知中心，不只在对话里提一次。
        owner_id = event.aggregate_id
        preference = session.exec(
            select(NotificationPreference).where(
                NotificationPreference.user_id == owner_id,
                NotificationPreference.event_type == event.event_type,
            )
        ).first()
        if preference is None or preference.enabled:
            existing = session.exec(
                select(UserNotification).where(
                    UserNotification.event_id == event.id,
                    UserNotification.user_id == owner_id,
                )
            ).first()
            if existing is None:
                session.add(
                    UserNotification(
                        event_id=event.id,
                        user_id=owner_id,
                        event_type=event.event_type,
                        resource_id=owner_id,
                    )
                )
        return
    if event.event_type == "profile.insights.requested":
        from app.persona.insights import maybe_generate_insights

        try:
            maybe_generate_insights(session, user_id=event.aggregate_id)
        except Exception:
            # Failure is recorded in ProfileInsightState.last_error; the next
            # 20 messages trigger a new attempt. Do not block the outbox.
            session.rollback()
        return
    if event.event_type in known_events:
        return
    raise ValueError(f"Unsupported outbox event type: {event.event_type}")


async def consume_outbox_event_job(ctx: dict[str, Any], event_id: str) -> None:
    del ctx
    await asyncio.to_thread(_consume_outbox_event, event_id)


def _consume_outbox_event(event_id: str) -> None:
    with Session(engine) as session:
        event = session.get(OutboxEvent, uuid.UUID(event_id))
        if not event or event.status == "PUBLISHED":
            return
        if event.status != "PENDING":
            raise ValueError(f"Outbox event in unexpected state: {event.status}")
        handle_outbox_event(session, event)
        event.status = "PUBLISHED"
        event.published_at = utc_now()
        session.add(event)
        session.commit()


async def prune_invite_attempts_job(ctx: dict[str, Any]) -> None:
    """Throttling only looks back one hour; keep two days for auditing."""

    del ctx
    from app.community.invite_codes import prune_attempts

    with Session(engine) as session:
        prune_attempts(session)


def _run_retention() -> dict[str, int]:
    from app.users_cleanup import run_retention

    with Session(engine) as session:
        return run_retention(session)


async def retention_job(ctx: dict[str, Any]) -> None:
    """Daily: purge what deactivated accounts left behind, the content users
    deleted, and old access-log rows (see app.users_cleanup)."""

    del ctx
    await asyncio.to_thread(_run_retention)


async def publish_outbox_job(ctx: dict[str, Any]) -> None:
    """Enqueue pending events; duplicate delivery is safe by consumer design."""
    redis = ctx["redis"]
    with Session(engine) as session:
        event_ids = session.exec(
            select(OutboxEvent.id)
            .where(OutboxEvent.status == "PENDING")
            .order_by(col(OutboxEvent.created_at))
            .limit(100)
        ).all()
    for event_id in event_ids:
        await redis.enqueue_job("consume_outbox_event_job", str(event_id))


class WorkerSettings:
    functions = [
        process_agent_run_job,
        publish_outbox_job,
        consume_outbox_event_job,
        prune_invite_attempts_job,
        fail_stalled_runs_job,
        retention_job,
    ]
    cron_jobs = [
        cron(
            publish_outbox_job,
            second={0, 10, 20, 30, 40, 50},
            run_at_startup=True,
        ),
        cron(prune_invite_attempts_job, hour={4}, minute={17}),
        cron(fail_stalled_runs_job, minute=set(range(0, 60, 5))),
        # Container clock is UTC: 19:40 UTC is 03:40 in Beijing.
        cron(retention_job, hour={19}, minute={40}),
    ]
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    max_jobs = settings.WORKER_MAX_JOBS
    max_tries = 5
    job_timeout = 300
