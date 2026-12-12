from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

CommunityRole = Literal["OWNER", "MODERATOR", "MEMBER"]
JoinPolicy = Literal["INVITE_ONLY", "REQUEST_APPROVAL"]
InvitePolicy = Literal["ADMINS", "ALL"]
CommunityKind = Literal["GROUP", "COMMUNITY", "PROJECT"]


class CommunityCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    kind: CommunityKind = "GROUP"
    slug: str | None = Field(default=None, min_length=3, max_length=64)
    description: str | None = Field(default=None, max_length=5000)
    join_policy: JoinPolicy = "INVITE_ONLY"
    invite_policy: InvitePolicy | None = None
    history_visible_to_new_members: bool = True
    allow_tiros: bool = True

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not normalized[0].isalnum() or any(
            not (character.isascii() and (character.isalnum() or character == "-"))
            for character in normalized
        ):
            raise ValueError(
                "slug must contain only ASCII letters, numbers, and hyphens"
            )
        return normalized


class CommunityPublic(BaseModel):
    id: UUID
    slug: str
    name: str
    kind: CommunityKind
    description: str | None
    owner_id: UUID
    status: str
    join_policy: str
    max_members: int
    invite_policy: InvitePolicy
    history_visible_to_new_members: bool
    allow_tiros: bool
    member_count: int
    created_at: datetime
    updated_at: datetime
    version: int
    my_alias: str = ""
    my_pinned: bool = False
    my_mute_mode: Literal["NONE", "IMPORTANT", "SILENT"] = "NONE"
    my_hidden: bool = False
    my_role: CommunityRole = "MEMBER"
    my_can_invite: bool = False
    my_unread_count: int = 0
    # newest message seq across the community's active rooms (0 = none): the chat list keys its
    # last-message preview on it, so it fetches a preview only when something new arrived
    last_message_seq: int = 0


class CommunityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    kind: CommunityKind | None = None
    join_policy: JoinPolicy | None = None
    invite_policy: InvitePolicy | None = None
    history_visible_to_new_members: bool | None = None
    allow_tiros: bool | None = None


class CommunityInviteCreate(BaseModel):
    source: str = Field(default="DIRECT", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    max_uses: int = Field(default=1, ge=1, le=10_000)
    expires_at: datetime
    allowed_email_domains: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("allowed_email_domains")
    @classmethod
    def normalize_domains(cls, values: list[str]) -> list[str]:
        normalized = [value.strip().lower().lstrip("@") for value in values]
        if any(not value or "." not in value for value in normalized):
            raise ValueError("allowed email domains must be valid domain names")
        return list(dict.fromkeys(normalized))


class CommunityInvitePublic(BaseModel):
    id: UUID
    community_id: UUID
    created_by: UUID
    source: str
    default_role: str
    status: str
    max_uses: int
    used_count: int
    expires_at: datetime
    allowed_email_domains: list[str]
    created_at: datetime
    revoked_at: datetime | None
    version: int


class CommunityInviteCreated(CommunityInvitePublic):
    token: str


class CommunityInvitePreview(BaseModel):
    community_id: UUID
    community_name: str
    community_description: str | None
    join_policy: JoinPolicy
    expires_at: datetime


class CommunityJoinRequestPublic(BaseModel):
    id: UUID
    community_id: UUID
    invite_id: UUID
    user_id: UUID
    status: str
    decided_by: UUID | None
    created_at: datetime
    updated_at: datetime
    version: int


class CommunityMembershipPublic(BaseModel):
    id: UUID
    community_id: UUID
    user_id: UUID
    role: str
    status: str
    joined_at: datetime | None
    left_at: datetime | None
    banned_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int


class CommunityDirectoryItem(BaseModel):
    user_id: UUID
    role: CommunityRole
    display_name: str
    handle: str | None
    avatar_media_id: UUID | None
    joined_at: datetime | None
    # From the member's PUBLIC page (blocked pairs are not listed at all).
    headline: str | None = None
    institution: str | None = None


class CommunityDirectoryPage(BaseModel):
    items: list[CommunityDirectoryItem]
    next_cursor: UUID | None = None


class CommunityMemberSettingPublic(BaseModel):
    community_id: UUID
    user_id: UUID
    alias: str
    nickname: str
    pinned: bool
    mute_mode: Literal["NONE", "IMPORTANT", "SILENT"]
    hidden: bool
    version: int


class CommunityMemberSettingUpdate(BaseModel):
    alias: str | None = Field(default=None, max_length=30)
    nickname: str | None = Field(default=None, max_length=20)
    pinned: bool | None = None
    mute_mode: Literal["NONE", "IMPORTANT", "SILENT"] | None = None
    hidden: bool | None = None


class CommunityMembershipRoleUpdate(BaseModel):
    role: Literal["MODERATOR", "MEMBER"]


ShareableProfileField = Literal[
    "headline",
    "bio",
    "skills",
    "interests",
    "availability",
    "location_scope",
    "approved_summary",
]


class CommunityProfileProjectionUpsert(BaseModel):
    headline: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, max_length=5000)
    skills: list[str] = Field(default_factory=list, max_length=100)
    interests: list[str] = Field(default_factory=list, max_length=100)
    availability: dict[str, object] = Field(default_factory=dict)
    location_scope: dict[str, object] = Field(default_factory=dict)
    shared_fields: list[ShareableProfileField] = Field(
        default_factory=list, max_length=20
    )
    approved_summary: str | None = Field(default=None, max_length=5000)
    source_profile_version: int | None = Field(default=None, ge=1)
    source_memory_ids: list[UUID] = Field(default_factory=list, max_length=100)
    valid_until: datetime | None = None


class CommunityProfileProjectionPublic(BaseModel):
    id: UUID
    community_id: UUID
    user_id: UUID
    status: str
    headline: str | None
    bio: str | None
    skills: list[str]
    interests: list[str]
    availability: dict[str, object]
    location_scope: dict[str, object]
    shared_fields: list[str]
    approved_summary: str | None
    source_profile_version: int | None
    source_memory_ids: list[str]
    consent_version: int
    valid_until: datetime | None
    created_at: datetime
    updated_at: datetime
    revoked_at: datetime | None
    version: int


class CommunityMemberProjectionPublic(BaseModel):
    user_id: UUID
    headline: str | None = None
    bio: str | None = None
    skills: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    availability: dict[str, object] = Field(default_factory=dict)
    location_scope: dict[str, object] = Field(default_factory=dict)
    approved_summary: str | None = None
    consent_version: int


class InviteCodePublic(BaseModel):
    """The community's single current invite code (界面1 邀请管理)."""

    community_id: UUID
    code: str
    status: str
    used_count: int
    max_uses: int
    expires_at: datetime
    created_at: datetime
    join_url: str = Field(description="Encode this URL in the QR code.")
    can_revoke: bool


class InviteCodeHistoryItem(BaseModel):
    code: str
    status: Literal["ACTIVE", "REVOKED", "EXPIRED", "EXHAUSTED"]
    used_count: int
    max_uses: int
    expires_at: datetime
    created_at: datetime
    retired_at: datetime | None


class InviteCodePreview(BaseModel):
    """Safe pre-login summary for 界面2 (邀请你加入群聊)."""

    community_id: UUID
    community_name: str
    community_description: str | None
    owner_name: str | None
    member_count: int
    max_members: int | None = None
    is_full: bool = False
    expires_at: datetime
    already_member: bool = False
    # 项目说明 preview (first 200 characters each), null when there is none.
    brief_goal: str | None = None
    brief_roles_needed: str | None = None
    """True: the viewer is already in this group (show 「你已在该群聊中」 and a
    link into the group instead of the join button). Also true for an expired
    or used-up code the member still has."""


class InviteCodeJoinResult(BaseModel):
    status: Literal["JOINED", "ALREADY_MEMBER"]
    community_id: UUID
    community_name: str
    room_id: UUID = Field(description="Default group chat to open after joining.")
    membership: CommunityMembershipPublic
    contact_names: list[str] = Field(
        description="Up to 10 of your contacts who are already in this community."
    )
    contact_total: int
    message: str = Field(description="Ready-to-show text, e.g. 你已成功加入「XX」群聊")


BRIEF_TEXT_MAX = 2000
BRIEF_PROGRESS_MAX = 4000


class BriefLink(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=8, max_length=2000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Link title cannot be blank")
        return value

    @field_validator("url")
    @classmethod
    def http_only(cls, value: str) -> str:
        value = value.strip()
        lowered = value.lower()
        if not (lowered.startswith("http://") or lowered.startswith("https://")) or any(
            char.isspace() for char in value
        ):
            raise ValueError("Links must be http:// or https:// addresses")
        return value


class CommunityBriefFields(BaseModel):
    goal: str = Field(default="", max_length=BRIEF_TEXT_MAX)
    roles_needed: str = Field(default="", max_length=BRIEF_TEXT_MAX)
    requirements: str = Field(default="", max_length=BRIEF_TEXT_MAX)
    progress: str = Field(default="", max_length=BRIEF_PROGRESS_MAX)
    links: list[BriefLink] = Field(default_factory=list, max_length=10)


class CommunityBriefUpdate(CommunityBriefFields):
    """PUT replaces the whole brief. If-Match: the version from GET (0 when
    there is no brief yet). ``ai_assisted``: the text came from a Tiro draft."""

    ai_assisted: bool = False


class CommunityBriefPublic(CommunityBriefFields):
    community_id: UUID
    updated_at: datetime | None
    updated_by: UUID | None
    # 0: nothing written yet.
    version: int
    can_edit: bool = False
    # 「AI 辅助生成」 label: saved from a Tiro draft.
    ai_assisted: bool = False


class CommunityBriefDraftRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=4000)


class CommunityBriefDraft(CommunityBriefFields):
    """Not saved: show it for editing, then PUT it."""

    message_count: int
    ai_generated: bool = True


class CommunityBriefApplySummary(BaseModel):
    message_id: UUID
