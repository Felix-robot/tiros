"""Tables for app.compliance (consent records, phone binding, moderation flags)."""

import uuid
from datetime import datetime

from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class ConsentRecord(SQLModel, table=True):
    """One 同意 of the user agreement + privacy policy (first-open consent sheet).

    Signed-in users also get ``user.terms_version`` / ``terms_accepted_at``
    updated; signed-out visitors are recorded by an anonymous device id."""

    __tablename__ = "consent_record"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID | None = Field(default=None, foreign_key="user.id", index=True, ondelete="CASCADE")
    device_id: str | None = Field(default=None, max_length=64, index=True)
    version: str = Field(max_length=32)
    cross_border: bool = True
    created_at: datetime = Field(default_factory=utc_now)


class UserPhone(SQLModel, table=True):
    """A verified phone number (E.164, e.g. +8613800138000), one per account."""

    __tablename__ = "user_phone"

    user_id: uuid.UUID = Field(foreign_key="user.id", primary_key=True, ondelete="CASCADE")
    phone_e164: str = Field(max_length=20, unique=True, index=True)
    verified_at: datetime = Field(default_factory=utc_now)


class PhoneCode(SQLModel, table=True):
    """An SMS verification code (stored hashed), 6 digits, valid 5 minutes."""

    __tablename__ = "phone_code"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    phone_e164: str = Field(max_length=20, index=True)
    code_hash: str = Field(max_length=64)
    attempts: int = 0
    expires_at: datetime
    used_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ModerationFlag(SQLModel, table=True):
    """Something the content-safety check marked 「建议人工复核」 (Review): it was
    allowed, and waits here for an admin. ``kind`` is what was checked (post,
    comment, message, profile, group, announcement, team_card, image)."""

    __tablename__ = "moderation_flag"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    kind: str = Field(max_length=24, index=True)
    user_id: uuid.UUID | None = Field(default=None, foreign_key="user.id", index=True, ondelete="SET NULL")
    ref_id: str | None = Field(default=None, max_length=64)
    excerpt: str = Field(default="", max_length=500)
    media_id: uuid.UUID | None = None
    label: str = Field(default="", max_length=64)
    status: str = Field(default="OPEN", max_length=16, index=True)
    created_at: datetime = Field(default_factory=utc_now)
    resolved_at: datetime | None = None
    resolved_by: uuid.UUID | None = None
