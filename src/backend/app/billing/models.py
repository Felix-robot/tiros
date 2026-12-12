import uuid
from datetime import UTC, datetime

from sqlalchemy import Index
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class Entitlement(SQLModel, table=True):
    """一段时间内的一个套餐：给个人（scope=user）或给群（scope=community）。

    到期不用任何任务处理：只算 starts_at <= 现在 < ends_at 且没撤销的行。"""

    __tablename__ = "billing_entitlement"
    __table_args__ = (
        Index("ix_billing_ent_user_active", "user_id", "ends_at"),
        Index("ix_billing_ent_comm_active", "community_id", "ends_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    scope: str = Field(max_length=16)  # user | community
    user_id: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    community_id: uuid.UUID | None = Field(default=None, foreign_key="community.id")
    plan: str = Field(max_length=16)
    starts_at: datetime
    ends_at: datetime
    source: str = Field(max_length=16)  # redeem | admin | payment
    order_id: uuid.UUID | None = Field(default=None, foreign_key="billing_order.id")
    redeem_code_id: uuid.UUID | None = Field(
        default=None, foreign_key="billing_redeem_code.id"
    )
    granted_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    note: str = Field(default="", max_length=200)
    revoked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Order(SQLModel, table=True):
    __tablename__ = "billing_order"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)  # 下单的人
    community_id: uuid.UUID | None = Field(default=None, foreign_key="community.id")
    sku: str = Field(max_length=32)
    plan: str = Field(max_length=16)
    amount_fen: int
    currency: str = Field(default="CNY", max_length=8)
    provider: str = Field(max_length=16)  # manual | wechatpay | alipay
    provider_ref: str | None = Field(default=None, max_length=128)
    status: str = Field(default="PENDING", max_length=16, index=True)
    # PENDING | PAID | CANCELLED | REFUNDED
    contact: str = Field(default="", max_length=100)  # 手动开通时留的联系方式
    confirmed_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    paid_at: datetime | None = None


class RedeemCode(SQLModel, table=True):
    """一次性兑换码。只存哈希，明文只在生成时返回一次。"""

    __tablename__ = "billing_redeem_code"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    code_hash: str = Field(unique=True, max_length=64)
    hint: str = Field(max_length=8)  # 末 4 位，方便管理员对账
    plan: str = Field(max_length=16)
    days: int = Field(ge=1)
    batch: str = Field(default="", max_length=64)
    created_by: uuid.UUID = Field(foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime | None = None  # 码本身的有效期
    redeemed_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    redeemed_at: datetime | None = None
    redeemed_community_id: uuid.UUID | None = Field(
        default=None, foreign_key="community.id"
    )
