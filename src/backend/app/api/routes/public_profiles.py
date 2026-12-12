import re
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, status
from pydantic import ValidationError, field_validator
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, SQLModel, col, select

from app.agent.models import Profile, utc_now
from app.api.deps import CurrentUser, SessionDep
from app.content.profiles import PublicProfile, PublicProfileTag
from app.content.service import hidden_author_ids, related_people_ids, search_needle
from app.marketplace.service import get_or_create_profile
from app.persona.schemas import TAG_MAX_CHARS, TAGS_MAX, ProfileTagsUpdate
from app.persona.service import featured_tags, stranger_ids, sync_public_tags

router = APIRouter(tags=["public-profiles"])
HANDLE = re.compile(r"^[a-z][a-z0-9_-]{2,31}$")


class PublicProfileUpsert(SQLModel):
    handle: str = Field(min_length=3, max_length=32)
    display_name: str = Field(min_length=1, max_length=80)
    bio: str = Field(default="", max_length=1000)
    institution: str = Field(default="", max_length=120)
    # One line shown under the name on cards. Left out (null) = unchanged.
    headline: str | None = Field(default=None, max_length=60)
    visibility: Literal["PUBLIC", "PRIVATE"] = "PRIVATE"
    search_visible: bool = False
    recommend_visible: bool = False
    reply_history_visible: bool = False

    @field_validator("handle")
    @classmethod
    def valid_handle(cls, value: str) -> str:
        value = value.strip().lower()
        if not HANDLE.fullmatch(value):
            raise ValueError("Handle must begin with a letter and use 3-32 lowercase letters, digits, _ or -")
        return value

    @field_validator("display_name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Display name cannot be blank")
        return value


class PublicTagCreate(SQLModel):
    text: str = Field(min_length=1, max_length=40)


class PublicTagView(SQLModel):
    id: uuid.UUID
    text: str
    confirmed_at: datetime


class PublicProfileView(SQLModel):
    user_id: uuid.UUID
    handle: str
    display_name: str
    bio: str
    institution: str
    headline: str = ""
    avatar_media_id: uuid.UUID | None
    cover_media_id: uuid.UUID | None
    visibility: str
    search_visible: bool
    recommend_visible: bool
    reply_history_visible: bool
    version: int
    tags: list[PublicTagView]


def profile_view(
    session: SessionDep, profile: PublicProfile, featured: list[str] | None = None
) -> PublicProfileView:
    """``featured`` (normalized tag names) limits the tags to those, in that
    order: what a stranger may see."""

    tags = list(
        session.exec(
            select(PublicProfileTag)
            .where(PublicProfileTag.user_id == profile.user_id)
            .order_by(col(PublicProfileTag.confirmed_at), col(PublicProfileTag.id))
        ).all()
    )
    if featured is not None:
        by_name = {tag.normalized_tag: tag for tag in tags}
        tags = [by_name[name] for name in featured if name in by_name]
    return PublicProfileView(
        user_id=profile.user_id, handle=profile.handle, display_name=profile.display_name,
        bio=profile.bio, institution=profile.institution, headline=profile.headline,
        avatar_media_id=profile.avatar_media_id, cover_media_id=profile.cover_media_id,
        visibility=profile.visibility, search_visible=profile.search_visible,
        recommend_visible=profile.recommend_visible,
        reply_history_visible=profile.reply_history_visible, version=profile.version,
        tags=[PublicTagView(id=tag.id, text=tag.text, confirmed_at=tag.confirmed_at) for tag in tags],
    )


def profile_views_for(
    session: SessionDep, viewer_id: uuid.UUID, profiles: list[PublicProfile]
) -> list[PublicProfileView]:
    """Profiles as the viewer may see them. Like the person page: strangers
    get only the featured tags (the first three when none are chosen); self,
    contacts and group-mates get all tags."""

    strangers = stranger_ids(
        session, viewer_id, [profile.user_id for profile in profiles]
    )
    featured: dict[uuid.UUID, list[str]] = {}
    if strangers:
        for persona in session.exec(
            select(Profile).where(col(Profile.owner_id).in_(strangers))
        ).all():
            featured[persona.owner_id] = [
                tag.casefold() for tag in featured_tags(persona)
            ]
    return [
        profile_view(
            session,
            profile,
            featured=featured.get(profile.user_id, [])
            if profile.user_id in strangers
            else None,
        )
        for profile in profiles
    ]


@router.get("/profiles/me/public", response_model=PublicProfileView | None)
def get_my_public_profile(session: SessionDep, current_user: CurrentUser) -> PublicProfileView | None:
    """200 with null when the page is not set up yet: a new account loads
    this on every home visit, and a 404 there is a console error, not news."""
    profile = session.exec(select(PublicProfile).where(PublicProfile.user_id == current_user.id)).first()
    if profile is None:
        return None
    return profile_view(session, profile)


@router.put("/profiles/me/public", response_model=PublicProfileView)
def put_my_public_profile(session: SessionDep, current_user: CurrentUser,
                          data: PublicProfileUpsert, if_match: str | None = Header(default=None)) -> PublicProfileView:
    profile = session.exec(select(PublicProfile).where(PublicProfile.user_id == current_user.id)).first()
    if profile is None:
        if if_match is not None:
            raise HTTPException(status_code=412, detail={"code": "PUBLIC_PROFILE_VERSION_MISMATCH", "message": "Profile does not exist"})
        profile = PublicProfile(user_id=current_user.id, handle=data.handle, display_name=data.display_name)
    else:
        if if_match is None:
            raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
        if if_match.strip('"') != str(profile.version):
            raise HTTPException(status_code=412, detail={"code": "PUBLIC_PROFILE_VERSION_MISMATCH", "message": "Profile version changed"})
        profile.version += 1
    profile.handle = data.handle
    profile.display_name = data.display_name
    profile.bio = data.bio.strip()
    profile.institution = data.institution.strip()
    if data.headline is not None:
        profile.headline = " ".join(data.headline.split())
    profile.visibility = data.visibility
    # Stored as chosen even while PRIVATE (every reader also requires PUBLIC),
    # so switching back to PUBLIC restores them.
    profile.search_visible = data.search_visible
    profile.recommend_visible = data.recommend_visible and data.search_visible
    profile.reply_history_visible = data.reply_history_visible
    profile.updated_at = utc_now()
    session.add(profile)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "HANDLE_TAKEN", "message": "Handle is already in use"})
    session.refresh(profile)
    return profile_view(session, profile)


@router.post("/profiles/me/tags", response_model=PublicTagView, status_code=status.HTTP_201_CREATED)
def add_my_public_tag(session: SessionDep, current_user: CurrentUser, data: PublicTagCreate) -> PublicTagView:
    """Adds to the one tag list (persona ``Profile.tags``, max 10 × 20 字);
    the public tag rows mirror it."""

    profile = session.exec(select(PublicProfile).where(PublicProfile.user_id == current_user.id)).first()
    if profile is None:
        raise HTTPException(status_code=404, detail={"code": "PUBLIC_PROFILE_NOT_FOUND", "message": "Public profile not created"})
    text = " ".join(data.text.split())
    normalized = text.casefold()
    if not text:
        raise HTTPException(status_code=400, detail={"code": "TAG_EMPTY", "message": "Tag cannot be blank"})
    persona = get_or_create_profile(session, current_user.id)
    current = list(persona.tags or [])
    if normalized not in {tag.casefold() for tag in current}:
        try:
            update = ProfileTagsUpdate(tags=[*current, text], featured=list(persona.featured_tags or []))
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail={
                "code": "TAG_INVALID", "message": f"最多 {TAGS_MAX} 个标签，每个最多 {TAG_MAX_CHARS} 个字",
            }) from exc
        persona.tags = update.tags
        persona.featured_tags = update.featured
        persona.version += 1
        persona.updated_at = utc_now()
        session.add(persona)
        sync_public_tags(session, current_user.id, persona.tags)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail={"code": "TAG_CONFLICT", "message": "Tag already exists"})
    tag = session.exec(select(PublicProfileTag).where(
        PublicProfileTag.user_id == current_user.id,
        PublicProfileTag.normalized_tag == normalized,
    )).one()
    return PublicTagView(id=tag.id, text=tag.text, confirmed_at=tag.confirmed_at)


@router.delete("/profiles/me/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_my_public_tag(session: SessionDep, current_user: CurrentUser, tag_id: uuid.UUID) -> None:
    tag = session.exec(select(PublicProfileTag).where(
        PublicProfileTag.id == tag_id, PublicProfileTag.user_id == current_user.id,
    )).first()
    if tag is None:
        raise HTTPException(status_code=404, detail={"code": "TAG_NOT_FOUND", "message": "Tag not found"})
    persona = get_or_create_profile(session, current_user.id)
    persona.tags = [item for item in persona.tags or [] if item.casefold() != tag.normalized_tag]
    persona.featured_tags = [
        item for item in persona.featured_tags or [] if item.casefold() != tag.normalized_tag
    ]
    persona.version += 1
    persona.updated_at = utc_now()
    session.add(persona)
    sync_public_tags(session, current_user.id, persona.tags)
    session.commit()


@router.get("/profiles/{handle}", response_model=PublicProfileView)
def get_public_profile(session: SessionDep, current_user: CurrentUser, handle: str) -> PublicProfileView:
    profile = session.exec(select(PublicProfile).where(PublicProfile.handle == handle.lower())).first()
    if profile is None or profile.visibility != "PUBLIC" or profile.user_id in hidden_author_ids(session, current_user.id):
        raise HTTPException(status_code=404, detail={"code": "PUBLIC_PROFILE_NOT_FOUND", "message": "Public profile not found"})
    return profile_views_for(session, current_user.id, [profile])[0]


@router.get("/search/people", response_model=list[PublicProfileView])
def search_people(session: SessionDep, current_user: CurrentUser, q: str = Query(min_length=1, max_length=80),
                  limit: int = Query(default=20, ge=1, le=50)) -> list[PublicProfileView]:
    hidden = hidden_author_ids(session, current_user.id)
    needle = search_needle(q)
    if needle == "%%":
        return []
    # People you already sent (or got) a contact request from, or are
    # connected with, stay findable (shown as 已申请 / 已是联系人) even when
    # they turned 允许被搜索 off.
    related = related_people_ids(session, current_user.id)
    statement = select(PublicProfile).where(
        PublicProfile.visibility == "PUBLIC",
        or_(col(PublicProfile.search_visible).is_(True), col(PublicProfile.user_id).in_(related)),
        col(PublicProfile.user_id).not_in(hidden),
        or_(col(PublicProfile.handle).ilike(needle, escape="!"),
            col(PublicProfile.display_name).ilike(needle, escape="!"),
            col(PublicProfile.institution).ilike(needle, escape="!")),
    ).order_by(col(PublicProfile.handle)).limit(limit)
    return profile_views_for(session, current_user.id, list(session.exec(statement).all()))
