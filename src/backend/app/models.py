import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import EmailStr, field_validator
from sqlalchemy import Index, true
from sqlmodel import Field, Relationship, SQLModel


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)
    # Consent records for the sign-up page: which version of the user
    # agreement and privacy policy was accepted, and the separate consent to
    # storing data in Hong Kong (cross-border transfer). Both are required.
    terms_version: str = Field(min_length=1, max_length=32)
    cross_border_consent: bool
    # The emailed verification code; required only while the server can send
    # email (see /utils/public-config ``email_code_required``).
    email_code: str | None = Field(default=None, max_length=12)

    @field_validator("terms_version")
    @classmethod
    def _terms_version_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("terms_version must not be blank")
        return value

    @field_validator("cross_border_consent")
    @classmethod
    def _cross_border_consent_given(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("cross_border_consent must be true")
        return value


# Properties to receive via API on update, all are optional
class UserUpdate(SQLModel):
    email: EmailStr | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_superuser: bool | None = None
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)
    # Required when ``email`` changes.
    current_password: str | None = Field(default=None, max_length=128)


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    tiros_recommendable: bool = Field(default=True)
    invitation_scope: str = Field(default="ANYONE", max_length=24)
    follows_visibility: str = Field(default="ALL", max_length=16)
    # 发送已读回执: reciprocal, so turning it off also hides other people's receipts from you.
    read_receipts: bool = Field(default=True, sa_column_kwargs={"server_default": true()})
    # 新手引导看完的时间: kept on the server so a new device or a browser without storage (WeChat PC) doesn't replay it.
    guide_done_at: datetime | None = None
    privacy_version: int = Field(default=1)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    # Carried in access and reset tokens as ``ver``; bumped on password
    # change, password reset, email change and "sign out everywhere".
    token_version: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    terms_version: str | None = Field(default=None, max_length=32)
    terms_accepted_at: datetime | None = None
    cross_border_consent_at: datetime | None = None
    deactivated_at: datetime | None = None
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)


class UserIdentity(SQLModel, table=True):
    """An outside sign-in linked to an account (``provider`` "google",
    ``subject`` = the ID token's ``sub``, which never changes even when the
    Google account's email does)."""

    __tablename__ = "user_identity"
    __table_args__ = (
        Index("ux_user_identity_provider_subject", "provider", "subject", unique=True),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    provider: str = Field(max_length=16)
    subject: str = Field(max_length=255)
    email: str | None = Field(default=None, max_length=255)
    created_at: datetime = Field(default_factory=get_datetime_utc)
    last_login_at: datetime | None = None


class GoogleLogin(SQLModel):
    """POST /login/google. ``credential`` is the ID token from Google Identity
    Services. A first sign-in that would create an account must carry the
    same consents as the email sign-up form."""

    credential: str = Field(min_length=20, max_length=8192)
    terms_version: str | None = Field(default=None, max_length=32)
    cross_border_consent: bool | None = None


class GoogleLoginResult(SQLModel):
    """Either signed in (``access_token``), or ``needs_consent`` with the name
    and email from the Google account to show on the consent step."""

    access_token: str | None = None
    token_type: str = "bearer"
    needs_consent: bool = False
    created: bool = False
    email: str | None = None
    name: str | None = None


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None


class UserMeUpdated(UserPublic):
    """PATCH /users/me. Changing the email signs out every other device; the
    caller gets a fresh ``access_token`` (null when the email did not change)."""

    access_token: str | None = None
    token_type: str = "bearer"


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    pass


# Properties to receive on item update
class ItemUpdate(SQLModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


class PasswordUpdated(SQLModel):
    """PATCH /users/me/password: other devices are signed out; this one keeps
    working with the new ``access_token``."""

    message: str
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None
    ver: int = 0


ACCESS_LOG_EVENTS = (
    "REGISTER",
    "LOGIN",
    "LOGIN_FAILED",
    "PASSWORD_RESET",
    "LOGOUT_ALL",
    "DEACTIVATE",
)


class UserAccessLog(SQLModel, table=True):
    """Sign-in log kept for the legal 6-month retention (deleted after
    ACCESS_LOG_RETENTION_DAYS). Never holds passwords, tokens or a typed
    email: LOGIN_FAILED has a user_id only when the email exists."""

    __tablename__ = "user_access_log"
    __table_args__ = (
        Index("ix_user_access_log_user_created", "user_id", "created_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    event: str = Field(max_length=24)
    ip: str | None = Field(default=None, max_length=45)
    user_agent: str | None = Field(default=None, max_length=255)
    created_at: datetime = Field(default_factory=get_datetime_utc, index=True)


class UserAccessLogPublic(SQLModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    event: str
    ip: str | None
    user_agent: str | None
    created_at: datetime


class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


# Email verification codes (sign-up, password reset). Only an HMAC of the
# code is stored; a code expires after 10 minutes and allows 5 tries.
class EmailCode(SQLModel, table=True):
    __tablename__ = "email_code"
    __table_args__ = (Index("ix_email_code_email_purpose", "email", "purpose"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    email: str = Field(max_length=255)
    purpose: str = Field(max_length=16)
    code_hash: str = Field(max_length=64)
    attempts: int = Field(default=0)
    created_at: datetime = Field(default_factory=get_datetime_utc, index=True)
    expires_at: datetime
    consumed_at: datetime | None = Field(default=None)


class EmailCodeRequest(SQLModel):
    email: EmailStr = Field(max_length=255)
    purpose: Literal["signup", "reset"]


class EmailCodeSent(SQLModel):
    message: str
    resend_after: int
    expires_in: int


class NewPasswordWithCode(SQLModel):
    email: EmailStr = Field(max_length=255)
    code: str = Field(min_length=1, max_length=12)
    new_password: str = Field(min_length=8, max_length=128)


# Import domain models so SQLModel metadata and Alembic discover their tables.
import app.compliance.hooks  # noqa: E402, F401  (content moderation on flush)
from app.agent.models import (  # noqa: E402, F401
    AgentApproval,
    AgentDefinition,
    AgentDefinitionEvaluation,
    AgentDelegation,
    AgentDelegationRound,
    AgentMessage,
    AgentPreference,
    AgentRun,
    AgentSession,
    AgentSessionSummary,
    AgentStep,
    AgentToolCall,
    AiTokenUsage,
    AssistantArtifact,
    Circle,
    CircleMembership,
    Connection,
    ConnectionReadCursor,
    DemandRequest,
    ExperimentAssignment,
    InteractionEvent,
    JudgmentSet,
    MatchCandidate,
    MatchRun,
    MatchRunEvent,
    MemoryItem,
    MemoryProposal,
    ModelInferenceMetric,
    Offer,
    OfflineEvaluationRun,
    OutboxEvent,
    OutcomeFollowup,
    Profile,
    RankingDeployment,
    RankingDeploymentEvent,
    RankingModelVersion,
    RankingTrainingDataset,
    RequestPatchProposal,
    RequestVersion,
    SearchEmbedding,
    UserBlock,
    VisibilityPolicy,
)
from app.billing.models import Entitlement, Order, RedeemCode  # noqa: E402, F401
from app.community.models import (  # noqa: E402, F401
    Community,
    CommunityBrief,
    CommunityInvite,
    CommunityInviteRedemption,
    CommunityJoinRequest,
    CommunityMemberSetting,
    CommunityMembership,
    CommunityProfileProjection,
    CommunityProfileProjectionVersion,
    InviteCodeAttempt,
)
from app.community.org_models import CommunityAnnouncement, TeamCard  # noqa: E402, F401
from app.community.skills_models import CommunityBotSkill, UserApiKey  # noqa: E402, F401
from app.compliance.models import (  # noqa: E402, F401
    ConsentRecord,
    ModerationFlag,
    PhoneCode,
    UserPhone,
)
from app.content.media import (  # noqa: E402, F401
    MediaObject,
    MessageAttachment,
    PostMedia,
)
from app.content.models import (  # noqa: E402, F401
    Channel,
    ChannelMembership,
    Comment,
    CommentReaction,
    Follow,
    Post,
    PostAudience,
    PostBookmark,
    PostChannelTag,
    PostReaction,
    PostTopic,
)
from app.content.models import ContentReport as PostContentReport  # noqa: E402, F401
from app.content.profiles import PublicProfile, PublicProfileTag  # noqa: E402, F401
from app.messaging.models import (  # noqa: E402, F401
    CommunityMemberMute,
    CommunityMessage,
    CommunityRoom,
    CommunityRoomEvent,
    ContactRelation,
    ContentReport,
    DirectConversation,
    DirectConversationSetting,
    DirectMessage,
    DirectReadCursor,
    MessageReadCursor,
    ModerationAction,
)
from app.notifications.models import (  # noqa: E402, F401
    NotificationPreference,
    UserNotification,
)
from app.persona.models import (  # noqa: E402, F401
    ProfileInsight,
    ProfileInsightExclusion,
    ProfileInsightState,
)
from app.research.models import WebSearchUsage  # noqa: E402, F401
from app.stickers.models import MessageSticker, UserSticker  # noqa: E402, F401
