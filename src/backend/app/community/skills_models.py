"""Custom @Tiro bot skills per community and scoped user Open API keys."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, Column, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now

SKILL_TYPES = ("PROMPT", "FEISHU_WEBHOOK", "FEISHU_BITABLE", "HTTP_API")
API_KEY_SCOPES = ("read", "write", "feishu")


class CommunityBotSkill(SQLModel, table=True):
    """A custom @Tiro skill configured by a community's owner or moderators."""

    __tablename__ = "community_bot_skill"
    __table_args__ = (
        UniqueConstraint("community_id", "trigger", name="ux_community_bot_skill_trigger"),
        Index("ix_community_bot_skill_cid_enabled", "community_id", "enabled"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(
        foreign_key="community.id", index=True, ondelete="CASCADE"
    )
    name: str = Field(max_length=40)
    trigger: str = Field(max_length=32)
    description: str = Field(default="", max_length=240)
    skill_type: str = Field(default="PROMPT", max_length=24)
    config_json: dict[str, object] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    enabled: bool = Field(default=True)
    created_by: uuid.UUID = Field(foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class UserApiKey(SQLModel, table=True):
    """Scoped API key (tiros_sk_...) for Feishu, Bitable, n8n, Dify and DB connectors."""

    __tablename__ = "user_api_key"
    __table_args__ = (Index("ix_user_api_key_user_created", "user_id", "created_at"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    name: str = Field(max_length=64)
    key_prefix: str = Field(max_length=24)
    key_hash: str = Field(max_length=64, unique=True, index=True)
    scopes: list[str] = Field(
        default_factory=lambda: ["read", "write", "feishu"],
        sa_column=Column(JSON, nullable=False),
    )
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
