import re
import unicodedata
import uuid

from sqlmodel import Session, col, select

from app.agent.people_finder import rule_understanding
from app.community.models import Community, CommunityMembership
from app.community.policy import can_read_history
from app.content.profiles import PublicProfile, PublicProfileTag
from app.content.service import hidden_author_ids
from app.messaging.models import CommunityMessage
from app.messaging.schemas import GroupTirosCandidate, GroupTirosResult
from app.messaging.service import MessagingError, _active_room
from app.messaging.tiro_reply import tiro_ask
from app.models import User
from app.persona.service import matching_profile_text

MENTION = re.compile(r"@tiros?(?![a-z0-9_])", re.IGNORECASE)
STOP = re.compile(r"帮我|有没有|推荐|擅长|需要|一位|一个|找|会|做|的|人|谁|能")


def _terms(content: str) -> tuple[str, list[str]]:
    query = MENTION.sub("", content).strip()
    cleaned = unicodedata.normalize("NFKC", query).casefold()
    cleaned = STOP.sub(" ", cleaned)
    tokens = [
        token
        for token in re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9+#.]{2,}", cleaned)
        if token not in {"find", "looking", "for", "someone"}
    ]
    understood = rule_understanding(query)
    for syn in understood.get("terms") or []:
        norm_syn = unicodedata.normalize("NFKC", str(syn)).casefold().strip()
        if len(norm_syn) >= 2 and norm_syn not in tokens:
            tokens.append(norm_syn)
    out = ([cleaned.strip()] if len(cleaned.strip()) >= 2 else []) + tokens
    return query, list(dict.fromkeys(out))


def search_group_tiros(
    session: Session, *, room_id: uuid.UUID, message_id: uuid.UUID, viewer_id: uuid.UUID,
) -> GroupTirosResult:
    room, membership = _active_room(session, room_id=room_id, user_id=viewer_id)
    community = session.get(Community, room.community_id)
    message = session.get(CommunityMessage, message_id)
    if (community is None or not community.allow_tiros or message is None
        or message.room_id != room_id or message.deleted_at is not None
        or message.moderation_status != "VISIBLE" or not MENTION.search(message.content)
        or not can_read_history(community, membership, message.created_at)):
        raise MessagingError("GROUP_TIROS_NOT_FOUND", "Tiro lookup not available", 404)
    query, tokens = _terms(message.content)
    mode = tiro_ask(message.content) or "reply"
    if not tokens or mode != "people":
        # @Tiro 总结 asks for a room summary (app.messaging.summary); anything
        # without a find-people trigger gets Tiro's reply (app.messaging.tiro_reply).
        return GroupTirosResult(message_id=message_id, query=query, candidates=[],
                                total=0, mode=mode)
    hidden = hidden_author_ids(session, viewer_id)
    if message.sender_id in hidden:
        raise MessagingError("GROUP_TIROS_NOT_FOUND", "Tiro lookup not available", 404)
    profiles = session.exec(select(PublicProfile).join(
        CommunityMembership, col(CommunityMembership.user_id) == col(PublicProfile.user_id)
    ).join(
        User, col(User.id) == col(PublicProfile.user_id)
    ).where(
        CommunityMembership.community_id == community.id,
        CommunityMembership.status == "ACTIVE",
        PublicProfile.visibility == "PUBLIC",
        col(PublicProfile.search_visible).is_(True),
        col(PublicProfile.recommend_visible).is_(True),
        col(User.tiros_recommendable).is_(True),
        col(User.is_active).is_(True),
        PublicProfile.user_id != viewer_id,
        col(PublicProfile.user_id).not_in(hidden),
    )).all()
    if not profiles:
        return GroupTirosResult(message_id=message_id, query=query, candidates=[],
                                total=0, mode=mode)
    profile_user_ids = [p.user_id for p in profiles]
    tags_by_user: dict[uuid.UUID, list[PublicProfileTag]] = {}
    for tag in session.exec(
        select(PublicProfileTag).where(col(PublicProfileTag.user_id).in_(profile_user_ids))
    ).all():
        tags_by_user.setdefault(tag.user_id, []).append(tag)

    scored: list[tuple[int, GroupTirosCandidate]] = []
    for profile in profiles:
        matched: list[str] = []
        score = 0
        for tag in tags_by_user.get(profile.user_id, []):
            normalized = unicodedata.normalize("NFKC", tag.normalized_tag).casefold()
            if len(normalized) >= 2 and any(
                normalized in token or token in normalized for token in tokens
            ):
                matched.append(tag.text)
                score += 3
        _, extra_text = matching_profile_text(session, profile.user_id)
        haystack = unicodedata.normalize(
            "NFKC",
            f"{profile.headline or ''} {profile.bio or ''} {extra_text}",
        ).casefold()
        for token in tokens[1:] if len(tokens) > 1 else tokens:
            if len(token) >= 2 and token in haystack:
                score += 2
                if token not in {m.casefold() for m in matched} and len(matched) < 5:
                    matched.append(token)
        if score <= 0:
            continue
        scored.append((
            score,
            GroupTirosCandidate(
                user_id=profile.user_id,
                handle=profile.handle,
                display_name=profile.display_name,
                matched_tags=matched[:5],
                avatar_media_id=profile.avatar_media_id,
                headline=profile.headline or None,
                institution=profile.institution or None,
            ),
        ))
    ranked = [
        cand
        for _, cand in sorted(
            scored, key=lambda pair: (-pair[0], -len(pair[1].matched_tags), pair[1].handle)
        )
    ]
    return GroupTirosResult(message_id=message_id, query=query,
                            candidates=ranked[:20], total=len(ranked), mode=mode)
