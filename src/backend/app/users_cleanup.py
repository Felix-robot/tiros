"""注销账号：停用并匿名化，而不是硬删；到期后由每日任务硬删个人数据。

用户在群消息、帖子、Agent 会话等很多表里被外键引用，直接 ``DELETE user`` 会失败
（内测 12-10 线上实测 500）。注销时（``deactivate_account``）：
- 账号停用（``is_active=False``，旧令牌随即失效），邮箱换成匿名地址、密码作废，
  原邮箱可以重新注册；记下 ``deactivated_at``；
- 公开主页设为不公开、不可搜索、不进 Tiros 推荐；
- 退出所有群。自己是群主的：群里还有别人就把群主交给最早加入的管理员，
  没有管理员就交给最早加入的成员；没有别人就归档；
- 解除双方关注；删除 PA 名片；关闭进行中的需求、暂停上架的服务；
- 清空画像（三板块、标签、代表标签、简介、bio），删除画像洞察、公开标签镜像、
  记忆和记忆建议；Agent 会话归档；
- 帖子和评论标记为已删除，所有人都看不到；
- 删除自己的组队卡，从别人组队卡的申请名单里去掉；删除 Google 等外部登录、
  绑定的手机号和验证码、同意记录、收藏的表情；个人会员立即终止（订单按财务
  要求保留）。
群聊和私信里已发的消息保留，对方仍能看到，发送者显示为已注销的成员。

每日任务（``run_retention``，worker 里的 ``retention_job``）：
- 注销满 DEACTIVATED_ACCOUNT_PURGE_DAYS 天的账号：硬删 Agent 会话、消息、运行、
  会谈纪要等助手产物，记忆，以及他上传的全部媒体（数据库行和磁盘文件）；
- 删除满 DELETED_CONTENT_PURGE_DAYS 天的帖子、评论、消息：清空正文，删掉附件；
- 访问日志只留 ACCESS_LOG_RETENTION_DAYS 天；
- 邮箱验证码过期一天后删除。
"""

import logging
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete as sa_delete
from sqlalchemy import update as sa_update
from sqlmodel import Session, col, select

from app.agent.models import (
    AgentApproval,
    AgentMessage,
    AgentPreference,
    AgentRun,
    AgentSession,
    AgentSessionSummary,
    AgentStep,
    AgentToolCall,
    AssistantArtifact,
    DemandRequest,
    MemoryItem,
    MemoryProposal,
    Offer,
    OutboxEvent,
    PaShare,
    Profile,
    utc_now,
)
from app.billing.models import Entitlement
from app.community.models import Community, CommunityMembership
from app.community.org_models import TeamCard
from app.community.skills_models import UserApiKey
from app.compliance.models import ConsentRecord, PhoneCode, UserPhone
from app.content.media import (
    MediaObject,
    MessageAttachment,
    PostMedia,
    remove_media_files,
)
from app.content.models import Comment, Follow, Post, PostTopic
from app.content.profiles import PublicProfile, PublicProfileTag
from app.core.config import settings
from app.core.security import get_password_hash
from app.messaging.models import CommunityMessage, DirectMessage
from app.models import EmailCode, User, UserAccessLog, UserIdentity
from app.persona.models import (
    ProfileInsight,
    ProfileInsightExclusion,
    ProfileInsightState,
)
from app.research.models import WebSearchUsage
from app.stickers.models import ContentSticker, MessageSticker, UserSticker

logger = logging.getLogger(__name__)


def _successor(
    session: Session, community_id: uuid.UUID, owner_id: uuid.UUID
) -> CommunityMembership | None:
    """Earliest-joined admin (MODERATOR), else the earliest-joined member."""
    others = session.exec(
        select(CommunityMembership)
        .where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.status == "ACTIVE",
            CommunityMembership.user_id != owner_id,
        )
        .order_by(
            col(CommunityMembership.joined_at), col(CommunityMembership.created_at)
        )
    ).all()
    admins = [member for member in others if member.role == "MODERATOR"]
    return (admins or list(others) or [None])[0]


def _hand_over_or_archive(
    session: Session, membership: CommunityMembership, now: datetime
) -> None:
    community = session.get(Community, membership.community_id)
    if community is None or community.status == "ARCHIVED":
        return
    successor = (
        _successor(session, community.id, membership.user_id)
        if community.status == "ACTIVE"
        else None
    )
    if successor is None:
        community.status = "ARCHIVED"
    else:
        successor.role = "OWNER"
        successor.version += 1
        successor.updated_at = now
        session.add(successor)
        community.owner_id = successor.user_id
        session.add(
            OutboxEvent(
                aggregate_type="community_membership",
                aggregate_id=successor.id,
                event_type="community.membership.role_changed",
                payload={
                    "community_id": str(community.id),
                    "user_id": str(successor.user_id),
                    "role": "OWNER",
                },
            )
        )
    community.updated_at = now
    community.version += 1
    session.add(community)


def deactivate_account(session: Session, user: User) -> None:
    now = utc_now()
    memberships = session.exec(
        select(CommunityMembership).where(
            CommunityMembership.user_id == user.id,
            CommunityMembership.status == "ACTIVE",
        )
    ).all()
    for membership in memberships:
        if membership.role == "OWNER":
            _hand_over_or_archive(session, membership, now)
            membership.role = "MEMBER"
        membership.status = "LEFT"
        membership.left_at = now
        membership.updated_at = now
        membership.version += 1
        session.add(membership)

    profile = session.exec(
        select(PublicProfile).where(PublicProfile.user_id == user.id)
    ).first()
    if profile is not None:
        profile.visibility = "PRIVATE"
        profile.search_visible = False
        profile.recommend_visible = False
        profile.handle = f"deleted-{uuid.uuid4().hex[:20]}"
        profile.display_name = "已注销用户"
        profile.bio = ""
        profile.institution = ""
        profile.version += 1
        profile.updated_at = now
        session.add(profile)

    for follow in session.exec(
        select(Follow).where(
            (col(Follow.follower_id) == user.id) | (col(Follow.followee_id) == user.id)
        )
    ).all():
        session.delete(follow)

    for share in session.exec(select(PaShare).where(PaShare.owner_id == user.id)).all():
        session.delete(share)
    for request in session.exec(
        select(DemandRequest).where(
            DemandRequest.owner_id == user.id,
            col(DemandRequest.status).in_(["DRAFT", "OPEN", "PAUSED"]),
        )
    ).all():
        request.status = "CANCELLED"
        request.version += 1
        request.updated_at = now
        session.add(request)
        session.add(
            OutboxEvent(
                aggregate_type="demand_request",
                aggregate_id=request.id,
                event_type="REQUEST_CANCELLED",
                payload={"request_id": str(request.id), "version": request.version},
            )
        )
    for offer in session.exec(
        select(Offer).where(Offer.owner_id == user.id, Offer.status == "ACTIVE")
    ).all():
        offer.status = "PAUSED"
        offer.version += 1
        offer.updated_at = now
        session.add(offer)
        session.add(
            OutboxEvent(
                aggregate_type="offer",
                aggregate_id=offer.id,
                event_type="OFFER_PAUSED",
                payload={"offer_id": str(offer.id), "version": offer.version},
            )
        )

    persona = session.exec(select(Profile).where(Profile.owner_id == user.id)).first()
    if persona is not None:
        persona.cards = {}
        persona.tags = []
        persona.featured_tags = []
        persona.headline = None
        persona.bio = None
        persona.skills = []
        persona.location = None
        persona.version += 1
        persona.updated_at = now
        session.add(persona)
    session.execute(
        sa_delete(ProfileInsight).where(col(ProfileInsight.owner_id) == user.id)
    )
    session.execute(
        sa_delete(ProfileInsightExclusion).where(
            col(ProfileInsightExclusion.owner_id) == user.id
        )
    )
    session.execute(
        sa_delete(ProfileInsightState).where(
            col(ProfileInsightState.owner_id) == user.id
        )
    )
    session.execute(
        sa_delete(PublicProfileTag).where(col(PublicProfileTag.user_id) == user.id)
    )
    session.execute(sa_delete(MemoryItem).where(col(MemoryItem.owner_id) == user.id))
    session.execute(
        sa_delete(MemoryProposal).where(col(MemoryProposal.owner_id) == user.id)
    )
    session.execute(
        sa_update(AgentSession)
        .where(
            col(AgentSession.owner_id) == user.id,
            col(AgentSession.status) != "ARCHIVED",
        )
        .values(status="ARCHIVED", version=col(AgentSession.version) + 1)
    )
    session.execute(
        sa_update(Post)
        .where(col(Post.author_id) == user.id, col(Post.status) != "DELETED")
        .values(status="DELETED", deleted_at=now, version=col(Post.version) + 1)
    )
    session.execute(
        sa_update(Comment)
        .where(col(Comment.author_id) == user.id, col(Comment.status) != "DELETED")
        .values(status="DELETED", deleted_at=now)
    )

    # 组队卡：删掉自己的卡，并从别人卡片的申请名单里去掉自己。
    session.execute(sa_delete(TeamCard).where(col(TeamCard.user_id) == user.id))
    me = str(user.id)
    for card in session.exec(select(TeamCard)).all():
        if any(a.get("user_id") == me for a in card.applicants):
            card.applicants = [a for a in card.applicants if a.get("user_id") != me]
            session.add(card)
    # 外部登录（Google）、手机号、验证码、同意记录、开放 API 密钥立即删除。
    session.execute(sa_delete(UserIdentity).where(col(UserIdentity.user_id) == user.id))
    session.execute(sa_delete(UserApiKey).where(col(UserApiKey.user_id) == user.id))
    session.execute(sa_delete(UserPhone).where(col(UserPhone.user_id) == user.id))
    session.execute(sa_delete(PhoneCode).where(col(PhoneCode.user_id) == user.id))
    session.execute(
        sa_delete(ConsentRecord).where(col(ConsentRecord.user_id) == user.id)
    )
    # 个人会员立即终止；订单（Order）按财务要求保留，不删。
    session.execute(
        sa_update(Entitlement)
        .where(
            col(Entitlement.user_id) == user.id,
            Entitlement.scope == "user",
            col(Entitlement.revoked_at).is_(None),
        )
        .values(revoked_at=now)
    )
    # 收藏的表情立即清掉；上传的媒体文件在到期清理时删。
    session.execute(sa_delete(UserSticker).where(col(UserSticker.user_id) == user.id))

    user.is_active = False
    user.tiros_recommendable = False
    user.full_name = None
    user.email = f"deleted-{user.id.hex}@tiro.tryalook.cn"
    user.hashed_password = get_password_hash(secrets.token_urlsafe(32))
    user.token_version += 1
    user.deactivated_at = now
    session.add(user)
    session.commit()


# --------------------------------------------------------------------------
# Daily retention job
# --------------------------------------------------------------------------


def _delete_media(session: Session, media_ids: list[uuid.UUID]) -> int:
    """Delete media rows, what points at them, and their files on disk."""
    if not media_ids:
        return 0
    session.execute(sa_delete(PostMedia).where(col(PostMedia.media_id).in_(media_ids)))
    session.execute(
        sa_delete(UserSticker).where(col(UserSticker.media_id).in_(media_ids))
    )
    session.execute(
        sa_delete(MessageSticker).where(col(MessageSticker.media_id).in_(media_ids))
    )
    session.execute(
        sa_delete(ContentSticker).where(col(ContentSticker.media_id).in_(media_ids))
    )
    session.execute(
        sa_update(Comment)
        .where(col(Comment.media_id).in_(media_ids))
        .values(media_id=None)
    )
    session.execute(
        sa_delete(MessageAttachment).where(
            col(MessageAttachment.media_id).in_(media_ids)
        )
    )
    session.execute(
        sa_update(PublicProfile)
        .where(col(PublicProfile.avatar_media_id).in_(media_ids))
        .values(avatar_media_id=None)
    )
    session.execute(
        sa_update(PublicProfile)
        .where(col(PublicProfile.cover_media_id).in_(media_ids))
        .values(cover_media_id=None)
    )
    session.execute(sa_delete(MediaObject).where(col(MediaObject.id).in_(media_ids)))
    session.commit()
    for media_id in media_ids:
        remove_media_files(media_id)
    return len(media_ids)


def purge_account_data(session: Session, user_id: uuid.UUID) -> None:
    """Hard-delete a deactivated account's agent history, memory and media."""
    session_ids = list(
        session.exec(
            select(AgentSession.id).where(AgentSession.owner_id == user_id)
        ).all()
    )
    run_ids = list(
        session.exec(
            select(AgentRun.id).where(
                (col(AgentRun.user_id) == user_id)
                | col(AgentRun.session_id).in_(session_ids)
            )
        ).all()
    )
    session.execute(
        sa_delete(MemoryProposal).where(
            (col(MemoryProposal.owner_id) == user_id)
            | col(MemoryProposal.run_id).in_(run_ids)
            | col(MemoryProposal.session_id).in_(session_ids)
        )
    )
    if run_ids:
        session.execute(
            sa_delete(AgentApproval).where(col(AgentApproval.run_id).in_(run_ids))
        )
        session.execute(
            sa_delete(AgentToolCall).where(col(AgentToolCall.run_id).in_(run_ids))
        )
        session.execute(sa_delete(AgentStep).where(col(AgentStep.run_id).in_(run_ids)))
    if session_ids:
        session.execute(
            sa_delete(AgentMessage).where(col(AgentMessage.session_id).in_(session_ids))
        )
        session.execute(
            sa_delete(AgentSessionSummary).where(
                col(AgentSessionSummary.session_id).in_(session_ids)
            )
        )
    if run_ids:
        session.execute(sa_delete(AgentRun).where(col(AgentRun.id).in_(run_ids)))
    if session_ids:
        session.execute(
            sa_delete(AgentSession).where(col(AgentSession.id).in_(session_ids))
        )
    session.execute(sa_delete(MemoryItem).where(col(MemoryItem.owner_id) == user_id))
    session.execute(
        sa_delete(AssistantArtifact).where(col(AssistantArtifact.owner_id) == user_id)
    )
    session.execute(
        sa_delete(WebSearchUsage).where(col(WebSearchUsage.user_id) == user_id)
    )
    session.execute(sa_delete(UserIdentity).where(col(UserIdentity.user_id) == user_id))
    session.execute(
        sa_delete(AgentPreference).where(col(AgentPreference.owner_id) == user_id)
    )
    session.commit()
    session.execute(sa_delete(UserSticker).where(col(UserSticker.user_id) == user_id))
    session.commit()
    media_ids = list(
        session.exec(
            select(MediaObject.id).where(MediaObject.owner_id == user_id)
        ).all()
    )
    _delete_media(session, media_ids)


def purge_deactivated_accounts(session: Session, now: datetime | None = None) -> int:
    cutoff = (now or utc_now()) - timedelta(
        days=settings.DEACTIVATED_ACCOUNT_PURGE_DAYS
    )
    user_ids = session.exec(
        select(User.id).where(
            col(User.is_active).is_(False),
            col(User.deactivated_at).is_not(None),
            col(User.deactivated_at) < cutoff,
        )
    ).all()
    for user_id in user_ids:
        purge_account_data(session, user_id)
    return len(user_ids)


def purge_deleted_content(session: Session, now: datetime | None = None) -> int:
    """Remove the text and attachments of posts, comments and messages that
    were deleted more than DELETED_CONTENT_PURGE_DAYS ago."""
    cutoff = (now or utc_now()) - timedelta(days=settings.DELETED_CONTENT_PURGE_DAYS)
    post_ids = list(
        session.exec(
            select(Post.id).where(
                Post.status == "DELETED",
                col(Post.deleted_at).is_not(None),
                col(Post.deleted_at) < cutoff,
                (col(Post.body) != "") | col(Post.content_json).is_not(None),
            )
        ).all()
    )
    comment_ids = list(
        session.exec(
            select(Comment.id).where(
                Comment.status == "DELETED",
                col(Comment.deleted_at).is_not(None),
                col(Comment.deleted_at) < cutoff,
                Comment.body != "",
            )
        ).all()
    )
    attached_group = select(MessageAttachment.community_message_id).where(
        col(MessageAttachment.community_message_id).is_not(None)
    )
    group_ids = list(
        session.exec(
            select(CommunityMessage.id).where(
                col(CommunityMessage.deleted_at).is_not(None),
                col(CommunityMessage.deleted_at) < cutoff,
                (CommunityMessage.content != "")
                | col(CommunityMessage.id).in_(attached_group),
            )
        ).all()
    )
    attached_direct = select(MessageAttachment.direct_message_id).where(
        col(MessageAttachment.direct_message_id).is_not(None)
    )
    direct_ids = list(
        session.exec(
            select(DirectMessage.id).where(
                col(DirectMessage.deleted_at).is_not(None),
                col(DirectMessage.deleted_at) < cutoff,
                (DirectMessage.content != "")
                | col(DirectMessage.id).in_(attached_direct),
            )
        ).all()
    )
    media_ids: list[uuid.UUID] = []
    if post_ids:
        media_ids += session.exec(
            select(PostMedia.media_id).where(col(PostMedia.post_id).in_(post_ids))
        ).all()
        session.execute(
            sa_update(Post)
            .where(col(Post.id).in_(post_ids))
            .values(body="", content_json=None)
        )
        session.execute(
            sa_delete(ContentSticker).where(col(ContentSticker.post_id).in_(post_ids))
        )
        session.execute(
            sa_delete(PostTopic).where(col(PostTopic.post_id).in_(post_ids))
        )
    if comment_ids:
        media_ids += [
            media_id
            for media_id in session.exec(
                select(Comment.media_id).where(col(Comment.id).in_(comment_ids))
            ).all()
            if media_id is not None
        ]
        session.execute(
            sa_update(Comment)
            .where(col(Comment.id).in_(comment_ids))
            .values(body="", content_json=None)
        )
        session.execute(
            sa_delete(ContentSticker).where(
                col(ContentSticker.comment_id).in_(comment_ids)
            )
        )
    if group_ids or direct_ids:
        media_ids += session.exec(
            select(MessageAttachment.media_id).where(
                col(MessageAttachment.community_message_id).in_(group_ids)
                | col(MessageAttachment.direct_message_id).in_(direct_ids)
            )
        ).all()
    if group_ids:
        session.execute(
            sa_update(CommunityMessage)
            .where(col(CommunityMessage.id).in_(group_ids))
            .values(content="", content_json={})
        )
    if direct_ids:
        session.execute(
            sa_update(DirectMessage)
            .where(col(DirectMessage.id).in_(direct_ids))
            .values(content="", content_json=None)
        )
    session.commit()
    _delete_media(session, list(dict.fromkeys(media_ids)))
    return len(post_ids) + len(comment_ids) + len(group_ids) + len(direct_ids)


def prune_access_log(session: Session, now: datetime | None = None) -> int:
    cutoff = (now or utc_now()) - timedelta(days=settings.ACCESS_LOG_RETENTION_DAYS)
    result = session.execute(
        sa_delete(UserAccessLog).where(col(UserAccessLog.created_at) < cutoff)
    )
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def prune_email_codes(session: Session, now: datetime | None = None) -> int:
    cutoff = (now or utc_now()) - timedelta(days=1)
    result = session.execute(
        sa_delete(EmailCode).where(col(EmailCode.expires_at) < cutoff)
    )
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def run_retention(session: Session, now: datetime | None = None) -> dict[str, int]:
    summary = {
        "accounts": purge_deactivated_accounts(session, now),
        "content": purge_deleted_content(session, now),
        "access_log": prune_access_log(session, now),
        "email_codes": prune_email_codes(session, now),
    }
    logger.info("Retention job finished: %s", summary)
    return summary
