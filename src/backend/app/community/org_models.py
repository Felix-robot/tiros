"""社团版 / 赛事版的群工具：群公告、组队卡片。主办方群发和 @所有人 不单独建表（按群消息算）。"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class CommunityAnnouncement(SQLModel, table=True):
    """一个群一条置顶公告；清空就删掉这一行。"""

    __tablename__ = "community_announcement"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", unique=True, index=True)
    text: str = Field(sa_column=Column(Text, nullable=False))
    updated_by: uuid.UUID = Field(foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class TeamCard(SQLModel, table=True):
    """赛事群的组队卡片：每人每群一张，再发就是改。

    status: OPEN 找人中 / FULL 已满。applicants: [{"user_id", "at"}]，只给发卡人看。
    """

    __tablename__ = "team_card"
    __table_args__ = (UniqueConstraint("community_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    skills: str = Field(default="", max_length=120)
    looking_for: str = Field(default="", max_length=120)
    roles: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    team_size: int = Field(default=4, ge=2, le=50)
    have_count: int = Field(default=1, ge=1, le=50)
    note: str = Field(default="", max_length=300)
    status: str = Field(default="OPEN", max_length=16, index=True)
    applicants: list[dict[str, str]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)
