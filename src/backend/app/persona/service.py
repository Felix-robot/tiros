"""Personal page: three boards, tags, visibility (产品文档包 4.2 / 5)."""

import re
import secrets
import uuid
from typing import Any, Literal, NoReturn

from pydantic import ValidationError
from sqlmodel import Session, col, select

from app.agent.models import OutboxEvent, Profile, utc_now
from app.community.models import CommunityMembership
from app.marketplace.service import get_or_create_profile
from app.models import User
from app.persona.models import ProfileInsight
from app.persona.schemas import (
    FEATURED_TAGS_MAX,
    TAGS_MAX,
    ProfileCards,
    ProfileCardsPublic,
    ProfileCardsUpdate,
    ProfileTagsPublic,
    ProfileTagsUpdate,
    PublicInsight,
)

Relationship = Literal["SELF", "CONTACT", "CO_MEMBER", "STRANGER"]
EMPTY_OTHER = "ta 还没有留下什么"
EMPTY_SELF = "还没有填写，去填写"


class PersonaError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise PersonaError(code, message, status_code)


def check_version(profile: Profile, expected: int | None) -> None:
    if expected is not None and profile.version != expected:
        _fail("VERSION_CONFLICT", "Resource changed; reload before editing", 412)


def cards_of(profile: Profile) -> ProfileCards:
    try:
        return ProfileCards.model_validate(profile.cards or {})
    except ValidationError:
        # Stored data is always written through the validator; tolerate rows
        # edited by hand rather than failing the whole page.
        return ProfileCards()


def cards_public(profile: Profile) -> ProfileCardsPublic:
    cards = cards_of(profile)
    return ProfileCardsPublic(
        **cards.model_dump(),
        visibility=profile.cards_visibility,  # type: ignore[arg-type]
        is_empty=cards.has_no_content(),
        version=profile.version,
    )


def _bump(session: Session, profile: Profile, event_type: str) -> None:
    profile.version += 1
    profile.updated_at = utc_now()
    session.add(profile)
    session.add(
        OutboxEvent(
            aggregate_type="profile",
            aggregate_id=profile.id,
            event_type=event_type,
            payload={"owner_id": str(profile.owner_id), "version": profile.version},
        )
    )


def update_cards(
    session: Session,
    *,
    owner_id: uuid.UUID,
    data: ProfileCardsUpdate,
    expected_version: int | None,
) -> Profile:
    profile = get_or_create_profile(session, owner_id)
    check_version(profile, expected_version)
    cards = ProfileCards.model_validate(data.model_dump(exclude={"visibility"}))
    profile.cards = cards.model_dump(mode="json")
    profile.cards_visibility = data.visibility
    _bump(session, profile, "profile.cards.updated")
    session.commit()
    session.refresh(profile)
    try:
        from app.community.skills_service import notify_feishu_profile_card_updated

        notify_feishu_profile_card_updated(
            session, user_id=owner_id, profile=profile
        )
    except Exception:
        pass
    return profile


def featured_tags(profile: Profile) -> list[str]:
    tags = list(profile.tags or [])
    chosen = [tag for tag in (profile.featured_tags or []) if tag in tags]
    for tag in tags:
        if len(chosen) >= FEATURED_TAGS_MAX:
            break
        if tag not in chosen:
            chosen.append(tag)
    return chosen[:FEATURED_TAGS_MAX]


def tags_public(profile: Profile) -> ProfileTagsPublic:
    return ProfileTagsPublic(
        tags=list(profile.tags or []),
        featured=featured_tags(profile),
        version=profile.version,
    )


def update_tags(
    session: Session,
    *,
    owner_id: uuid.UUID,
    data: ProfileTagsUpdate,
    expected_version: int | None,
) -> Profile:
    profile = get_or_create_profile(session, owner_id)
    check_version(profile, expected_version)
    by_fold = {tag.casefold(): tag for tag in data.tags}
    profile.tags = list(data.tags)
    profile.featured_tags = [by_fold[tag.casefold()] for tag in data.featured]
    _bump(session, profile, "profile.tags.updated")
    sync_public_tags(session, owner_id, profile.tags)
    session.commit()
    session.refresh(profile)
    return profile


def sync_public_tags(session: Session, owner_id: uuid.UUID, tags: list[str]) -> None:
    """标签只有一份：个人画像的 ``Profile.tags``。V6 的公开标签表
    ``public_profile_tag`` 只做镜像（群内 @Tiros、Agent 上下文、搜索在读它），
    每次标签变化后按画像标签重建；保留下来的行沿用原来的 id 和确认时间。"""

    from app.content.profiles import PublicProfileTag

    wanted = {tag.casefold(): tag for tag in tags}
    rows = session.exec(
        select(PublicProfileTag).where(PublicProfileTag.user_id == owner_id)
    ).all()
    kept: set[str] = set()
    for row in rows:
        if row.normalized_tag in wanted and row.normalized_tag not in kept:
            kept.add(row.normalized_tag)
            if row.text != wanted[row.normalized_tag]:
                row.text = wanted[row.normalized_tag]
                session.add(row)
        else:
            session.delete(row)
    session.flush()
    for normalized, text in wanted.items():
        if normalized not in kept:
            session.add(
                PublicProfileTag(user_id=owner_id, text=text, normalized_tag=normalized)
            )


def apply_profile_proposal(profile: Profile, patch: dict[str, Any]) -> None:
    """Apply an approved Agent prefill ("保存后才生效").

    Validates exactly like the user-facing endpoints so an Agent proposal can
    never write values the form itself would reject.
    """

    for field in ("headline", "bio", "skills", "location"):
        if field in patch:
            setattr(profile, field, patch[field])
    if "cards" in patch and patch["cards"] is not None:
        merged = cards_of(profile).model_dump(mode="json")
        for board, values in dict(patch["cards"]).items():
            if board in merged and isinstance(values, dict):
                merged[board] = {**merged[board], **values}
        profile.cards = ProfileCards.model_validate(merged).model_dump(mode="json")
    if "tags" in patch and patch["tags"] is not None:
        # Tiros only suggests tags to add (第二轮第 4 条); approving them must not
        # drop the user's own tags. Existing tags win when the cap is reached.
        current = list(profile.tags or [])
        known = {tag.casefold() for tag in current}
        cleaned_incoming = [
            " ".join(str(tag).split())[:20]
            for tag in patch["tags"]
            if " ".join(str(tag).split())
        ]
        merged_tags = current + [
            tag for tag in cleaned_incoming if tag.casefold() not in known
        ]
        update = ProfileTagsUpdate(
            tags=merged_tags[:TAGS_MAX],
            featured=list(profile.featured_tags or []),
        )
        profile.tags = update.tags
        profile.featured_tags = update.featured


_HANDLE_CLEAN_RE = re.compile(r"[^a-z0-9_-]+")


def _allocate_handle(session: Session, user: User | None) -> str:
    from app.content.profiles import PublicProfile

    raw = ""
    if user and user.email:
        raw = user.email.split("@", 1)[0].lower()
    stem = _HANDLE_CLEAN_RE.sub("_", raw).strip("_-")
    if not stem or not stem[0].isalpha():
        stem = f"u_{stem}" if stem else "tiro"
    stem = stem[:22]
    if len(stem) < 3:
        stem = f"{stem}_u"
    for attempt in range(20):
        candidate = (
            stem
            if attempt == 0
            else f"{stem[:22]}_{secrets.token_hex(2)}"
        )[:32]
        exists = session.exec(
            select(PublicProfile.id).where(PublicProfile.handle == candidate)
        ).first()
        if exists is None:
            return candidate
    return f"u_{uuid.uuid4().hex[:12]}"


def _summary_from_cards(profile: Profile) -> str:
    cards = cards_of(profile)
    lines: list[str] = []
    if cards.doing.summary:
        lines.append(f"在做：{cards.doing.summary}")
    elif cards.doing.project or cards.doing.role:
        doing_bits = [x for x in (cards.doing.project, cards.doing.role) if x]
        lines.append(f"在做：{' · '.join(doing_bits)}")
    if cards.help_wanted.note or cards.help_wanted.options:
        want = cards.help_wanted.note or "、".join(cards.help_wanted.options)
        lines.append(f"在找：{want}")
    if cards.can_offer.summary:
        lines.append(f"可提供：{cards.can_offer.summary}")
    else:
        offers: list[str] = []
        for bucket in (
            cards.can_offer.projects,
            cards.can_offer.competitions,
            cards.can_offer.internships,
            cards.can_offer.works,
        ):
            offers.extend(item.text for item in bucket if item.text)
        if offers:
            lines.append(f"可提供：{'；'.join(offers[:2])}")
    return "\n".join(lines)[:1000]


def sync_public_profile_from_persona(
    session: Session,
    owner_id: uuid.UUID,
    profile: Profile,
    patch: dict[str, Any],
) -> None:
    """Ensure approving an AI-generated PROFILE_PATCH creates or updates the
    user's discoverable PublicProfile, tags, and published community cards so
    1-on-1 find_people and group @Tiro search immediately find them.
    """
    from app.community.models import CommunityProfileProjection
    from app.content.profiles import PublicProfile

    user = session.get(User, owner_id)
    public = session.exec(
        select(PublicProfile).where(PublicProfile.user_id == owner_id)
    ).first()
    created = False
    if public is None:
        display_name = (
            ((user.full_name or "").strip() if user else "")
            or (user.email.split("@", 1)[0] if user and user.email else "")
            or "Tiros 用户"
        )[:80]
        public = PublicProfile(
            user_id=owner_id,
            handle=_allocate_handle(session, user),
            display_name=display_name,
            visibility="PUBLIC",
            search_visible=True,
            recommend_visible=True,
        )
        created = True

    new_headline = str(patch.get("headline") or profile.headline or "").strip()[:60]
    if new_headline and ("headline" in patch or not public.headline):
        public.headline = new_headline

    new_bio = str(patch.get("bio") or profile.bio or "").strip()
    if not new_bio:
        new_bio = _summary_from_cards(profile)
    if new_bio and ("bio" in patch or not public.bio):
        public.bio = new_bio[:1000]

    if created:
        session.add(public)
    else:
        public.version += 1
        public.updated_at = utc_now()
        session.add(public)

    if profile.tags:
        sync_public_tags(session, owner_id, list(profile.tags))

    # Refresh any already-published community projection cards for fields the
    # user opted to share.
    projections = session.exec(
        select(CommunityProfileProjection).where(
            CommunityProfileProjection.user_id == owner_id,
            CommunityProfileProjection.status == "PUBLISHED",
        )
    ).all()
    for proj in projections:
        shared = set(proj.shared_fields or [])
        changed = False
        if "headline" in shared and public.headline:
            proj.headline = public.headline
            changed = True
        if "bio" in shared and public.bio:
            proj.bio = public.bio
            changed = True
        if "skills" in shared and (profile.skills or profile.tags):
            proj.skills = list(profile.skills or profile.tags or [])[:20]
            changed = True
        if changed:
            proj.updated_at = utc_now()
            proj.version += 1
            session.add(proj)


# --------------------------------------------------------------------------
# Relationship and visibility
# --------------------------------------------------------------------------


def contact_ids(session: Session, user_id: uuid.UUID) -> set[uuid.UUID]:
    """联系人 (产品文档 C-3): accepted match connections and accepted contact
    requests. Same definition as the feed, so the app agrees on who counts."""

    from app.content.service import contact_ids as shared_contact_ids

    return shared_contact_ids(session, user_id) - {user_id}


def are_contacts(session: Session, a: uuid.UUID, b: uuid.UUID) -> bool:
    return b in contact_ids(session, a)


def share_community(session: Session, a: uuid.UUID, b: uuid.UUID) -> bool:
    mine = select(CommunityMembership.community_id).where(
        CommunityMembership.user_id == a, CommunityMembership.status == "ACTIVE"
    )
    return (
        session.exec(
            select(CommunityMembership.id).where(
                CommunityMembership.user_id == b,
                CommunityMembership.status == "ACTIVE",
                col(CommunityMembership.community_id).in_(mine),
            )
        ).first()
        is not None
    )


def stranger_ids(
    session: Session, viewer_id: uuid.UUID, target_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """The targets that are STRANGER to the viewer (``relationship`` for many
    people at once: not self, not a contact, no shared group)."""

    targets = set(target_ids) - {viewer_id}
    if not targets:
        return set()
    targets -= contact_ids(session, viewer_id)
    if not targets:
        return set()
    mine = select(CommunityMembership.community_id).where(
        CommunityMembership.user_id == viewer_id, CommunityMembership.status == "ACTIVE"
    )
    co_members = session.exec(
        select(CommunityMembership.user_id).where(
            col(CommunityMembership.user_id).in_(targets),
            CommunityMembership.status == "ACTIVE",
            col(CommunityMembership.community_id).in_(mine),
        )
    ).all()
    return targets - set(co_members)


def relationship(
    session: Session, viewer_id: uuid.UUID, target_id: uuid.UUID
) -> Relationship:
    if viewer_id == target_id:
        return "SELF"
    if are_contacts(session, viewer_id, target_id):
        return "CONTACT"
    if share_community(session, viewer_id, target_id):
        return "CO_MEMBER"
    return "STRANGER"


def visible_insights(
    session: Session, *, target_id: uuid.UUID, rel: Relationship
) -> list[ProfileInsight]:
    """Confirmed insights the viewer may see. Pending never leaves the owner."""

    if rel == "SELF":
        scopes = ["PUBLIC", "PRIVATE", "CONTACTS"]
    elif rel == "CONTACT":
        scopes = ["PUBLIC", "CONTACTS"]
    else:
        scopes = ["PUBLIC"]
    return list(
        session.exec(
            select(ProfileInsight)
            .where(
                ProfileInsight.owner_id == target_id,
                ProfileInsight.status == "CONFIRMED",
                col(ProfileInsight.visibility).in_(scopes),
            )
            .order_by(col(ProfileInsight.category), col(ProfileInsight.created_at))
        ).all()
    )


def person_page(
    session: Session, *, viewer_id: uuid.UUID, target_id: uuid.UUID
) -> dict[str, Any]:
    from app.content.service import hidden_author_ids

    target = session.get(User, target_id)
    if not target or not target.is_active:
        _fail("USER_NOT_FOUND", "User not found", 404)
    # Like /profiles/{handle}: a block in either direction hides the page.
    if target_id in hidden_author_ids(session, viewer_id):
        _fail("USER_NOT_FOUND", "User not found", 404)
    rel = relationship(session, viewer_id, target_id)
    profile = session.exec(select(Profile).where(Profile.owner_id == target_id)).first()
    insights = visible_insights(session, target_id=target_id, rel=rel)
    if profile is None:
        tags: list[str] = []
        featured: list[str] = []
        cards: ProfileCards | None = ProfileCards()
        cards_hidden = False
        headline = None
    else:
        featured = featured_tags(profile)
        # 陌生人只看到名字下方的 3 个代表标签 (产品文档 5).
        tags = featured if rel == "STRANGER" else list(profile.tags or [])
        cards_hidden = rel != "SELF" and profile.cards_visibility != "PUBLIC"
        cards = None if cards_hidden else cards_of(profile)
        # The PA profile headline is private assistant data; only the owner
        # sees it here. Others see tags, boards and confirmed insights.
        headline = profile.headline if rel == "SELF" else None
    from app.content.service import name_of, visible_public_profiles  # noqa: PLC0415

    page = visible_public_profiles(session, viewer_id, [target_id]).get(target_id)
    if rel != "SELF":
        # The one-line intro people write on their public page (一句话介绍).
        headline = (page.headline or None) if page is not None else None
    nothing = not insights and (cards is None or cards.has_no_content()) and not tags
    return {
        "user_id": target_id,
        "full_name": target.full_name,
        # The same name the person's posts, comments and cards show.
        "display_name": name_of(target_id, page, target),
        "headline": headline,
        "is_self": rel == "SELF",
        "tags": tags,
        "featured_tags": featured,
        "cards": cards,
        "cards_hidden": cards_hidden,
        "insights": [
            PublicInsight(id=item.id, category=item.category, text=item.text)  # type: ignore[arg-type]
            for item in insights
        ],
        "empty_hint": (EMPTY_SELF if rel == "SELF" else EMPTY_OTHER)
        if nothing
        else None,
    }


def matching_profile_text(
    session: Session, owner_id: uuid.UUID
) -> tuple[set[str], str]:
    """Signals other people may use for matching (only what is public).

    Returns (tags, free text). Three boards count only when PUBLIC; insights
    only when CONFIRMED and PUBLIC (产品文档 4.1 参与匹配).
    """

    profile = session.exec(select(Profile).where(Profile.owner_id == owner_id)).first()
    if profile is None:
        return set(), ""
    tags = {tag.casefold() for tag in profile.tags or []}
    parts: list[str] = []
    if profile.cards_visibility == "PUBLIC":
        cards = cards_of(profile)
        parts.extend(cards.help_wanted.options)
        if cards.help_wanted.note:
            parts.append(cards.help_wanted.note)
        if cards.doing.summary:
            parts.append(cards.doing.summary)
        if cards.doing.project:
            parts.append(cards.doing.project)
        if cards.doing.role:
            parts.append(cards.doing.role)
        if cards.can_offer.summary:
            parts.append(cards.can_offer.summary)
        for items in (
            cards.can_offer.projects,
            cards.can_offer.competitions,
            cards.can_offer.internships,
            cards.can_offer.works,
        ):
            parts.extend(item.text for item in items)
    for insight in visible_insights(session, target_id=owner_id, rel="STRANGER"):
        parts.append(insight.text)
    return tags, " ".join(parts)
