"""权益计算：谁现在是什么套餐、额度多少；开通、撤销、兑换码、订单。

到期自动回到免费：所有判断都按当前时间现算，不需要定时任务。"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.billing import plans as P
from app.billing.models import Entitlement, Order, RedeemCode, utc_now
from app.billing.providers import Checkout, get_provider
from app.community.models import Community
from app.community.policy import can_manage_community

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 没有 0/O/1/I


class BillingError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def active_entitlements(
    session: Session,
    *,
    user_id: uuid.UUID | None = None,
    community_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> list[Entitlement]:
    now = now or utc_now()
    q = select(Entitlement).where(
        col(Entitlement.revoked_at).is_(None),
        col(Entitlement.starts_at) <= now,
        col(Entitlement.ends_at) > now,
    )
    if user_id is not None:
        q = q.where(Entitlement.scope == "user", Entitlement.user_id == user_id)
    else:
        q = q.where(
            Entitlement.scope == "community", Entitlement.community_id == community_id
        )
    return list(session.exec(q.order_by(col(Entitlement.ends_at).desc())).all())


def _latest_end(
    session: Session,
    plan: str,
    user_id: uuid.UUID | None,
    community_id: uuid.UUID | None,
) -> datetime | None:
    """同一对象同一套餐已买到的最晚日期（续费从这里接着算）。"""
    q = select(func.max(Entitlement.ends_at)).where(
        col(Entitlement.revoked_at).is_(None), Entitlement.plan == plan
    )
    q = (
        q.where(Entitlement.user_id == user_id)
        if user_id
        else q.where(Entitlement.community_id == community_id)
    )
    value = session.exec(q).one()
    return _aware(value) if value else None


# ---- 个人 -------------------------------------------------------------------


def user_plan(session: Session, user_id: uuid.UUID) -> tuple[str, datetime | None]:
    rows = [
        e for e in active_entitlements(session, user_id=user_id) if e.plan == P.PLUS
    ]
    if not rows:
        return P.FREE, None
    end = _latest_end(session, P.PLUS, user_id, None)
    return P.PLUS, end


def user_limits(session: Session, user_id: uuid.UUID) -> P.UserLimits:
    return P.user_limits(user_plan(session, user_id)[0])


# ---- 群 ---------------------------------------------------------------------


def community_plans(session: Session, community_id: uuid.UUID) -> list[Entitlement]:
    return active_entitlements(session, community_id=community_id)


def community_limits(session: Session, community: Community) -> P.CommunityLimits:
    plans = [e.plan for e in community_plans(session, community.id)]
    return P.community_limits(plans, community.max_members)


def effective_max_members(session: Session, community: Community) -> int:
    return community_limits(session, community).max_members


def community_has(session: Session, community_id: uuid.UUID, feature: str) -> bool:
    community = session.get(Community, community_id)
    return bool(community and feature in community_limits(session, community).features)


# ---- 开通、撤销 --------------------------------------------------------------


def grant(
    session: Session,
    *,
    plan: str,
    days: int,
    source: str,
    user_id: uuid.UUID | None = None,
    community_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    redeem_code_id: uuid.UUID | None = None,
    granted_by: uuid.UUID | None = None,
    note: str = "",
) -> Entitlement:
    if plan not in P.USER_PLANS + P.COMMUNITY_PLANS:
        raise BillingError("PLAN_UNKNOWN", "没有这个套餐")
    scope = P.plan_scope(plan)
    if (scope == "user") != bool(user_id) or (scope == "community") != bool(
        community_id
    ):
        raise BillingError("PLAN_SCOPE", "会员开给个人，社团版和赛事版开给群")
    if not 1 <= days <= 3660:
        raise BillingError("PLAN_DAYS", "时长不对")
    now = utc_now()
    start = max(now, _latest_end(session, plan, user_id, community_id) or now)
    row = Entitlement(
        scope=scope,
        user_id=user_id,
        community_id=community_id,
        plan=plan,
        starts_at=start,
        ends_at=start + timedelta(days=days),
        source=source,
        order_id=order_id,
        redeem_code_id=redeem_code_id,
        granted_by=granted_by,
        note=note[:200],
    )
    session.add(row)
    session.flush()
    return row


def revoke(session: Session, entitlement_id: uuid.UUID) -> Entitlement:
    row = session.get(Entitlement, entitlement_id)
    if row is None:
        raise BillingError("ENTITLEMENT_NOT_FOUND", "找不到这条开通记录", 404)
    if row.revoked_at is None:
        row.revoked_at = utc_now()
        session.add(row)
    return row


# ---- 兑换码 ------------------------------------------------------------------


def normalize_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _hash(code: str) -> str:
    return hashlib.sha256(normalize_code(code).encode()).hexdigest()


REDEEM_CODE_LENGTH = 6


def generate_codes(
    session: Session,
    *,
    plan: str,
    days: int,
    count: int = 1,
    created_by: uuid.UUID,
    batch: str = "",
    valid_days: int | None = 180,
    custom_codes: list[str] | None = None,
) -> list[str]:
    if plan not in P.USER_PLANS + P.COMMUNITY_PLANS:
        raise BillingError("PLAN_UNKNOWN", "没有这个套餐")
    if not 1 <= days <= 3660:
        raise BillingError("PLAN_DAYS", "时长不对")
    expires = utc_now() + timedelta(days=valid_days) if valid_days else None
    out: list[str] = []

    if custom_codes:
        if len(custom_codes) > 500:
            raise BillingError("CODE_COUNT", "一次最多生成 500 个")
        seen_hashes: set[str] = set()
        for item in custom_codes:
            raw = normalize_code(item)
            if not (4 <= len(raw) <= 24):
                raise BillingError("CODE_INVALID", "自定义兑换码长度需为 4-24 位字母或数字")
            digest = _hash(raw)
            if digest in seen_hashes or session.exec(
                select(RedeemCode.id).where(RedeemCode.code_hash == digest)
            ).first():
                raise BillingError("CODE_EXISTS", f"兑换码「{raw}」已存在", 409)
            seen_hashes.add(digest)
            session.add(
                RedeemCode(
                    code_hash=digest,
                    hint=raw[-4:],
                    plan=plan,
                    days=days,
                    batch=batch[:64],
                    created_by=created_by,
                    expires_at=expires,
                )
            )
            out.append(raw)
        session.flush()
        return out

    if not 1 <= count <= 500:
        raise BillingError("CODE_COUNT", "一次最多生成 500 个")
    minted_hashes: set[str] = set()
    for _ in range(count):
        for _attempt in range(20):
            raw = "".join(
                secrets.choice(CODE_ALPHABET) for _ in range(REDEEM_CODE_LENGTH)
            )
            digest = _hash(raw)
            if digest not in minted_hashes and not session.exec(
                select(RedeemCode.id).where(RedeemCode.code_hash == digest)
            ).first():
                minted_hashes.add(digest)
                break
        else:
            raise RuntimeError("Could not allocate unique 6-char redeem code")
        session.add(
            RedeemCode(
                code_hash=digest,
                hint=raw[-4:],
                plan=plan,
                days=days,
                batch=batch[:64],
                created_by=created_by,
                expires_at=expires,
            )
        )
        out.append(raw)
    session.flush()
    return out


def redeem(
    session: Session,
    *,
    user_id: uuid.UUID,
    code: str,
    community_id: uuid.UUID | None = None,
) -> Entitlement:
    row = session.exec(
        select(RedeemCode).where(RedeemCode.code_hash == _hash(code)).with_for_update()
    ).first()
    if row is None or (row.expires_at and _aware(row.expires_at) <= utc_now()):
        raise BillingError("CODE_INVALID", "兑换码不对或已过期，请核对后再试", 404)
    if row.redeemed_at is not None:
        raise BillingError("CODE_USED", "这个兑换码已经用过了", 409)
    target_community = None
    if P.plan_scope(row.plan) == "community":
        community = session.get(Community, community_id) if community_id else None
        if community is None:
            raise BillingError(
                "CODE_NEEDS_GROUP", "这是群套餐的兑换码，请在群设置里兑换", 409
            )
        if not can_manage_community(session, community, user_id):
            raise BillingError("CODE_NOT_ADMIN", "只有群主或管理员能给群开通", 403)
        target_community = community.id
    ent = grant(
        session,
        plan=row.plan,
        days=row.days,
        source="redeem",
        user_id=None if target_community else user_id,
        community_id=target_community,
        redeem_code_id=row.id,
        granted_by=user_id,
    )
    row.redeemed_by, row.redeemed_at = user_id, utc_now()
    row.redeemed_community_id = target_community
    session.add(row)
    return ent


# ---- 订单 --------------------------------------------------------------------


def create_order(
    session: Session,
    *,
    user_id: uuid.UUID,
    sku: str,
    provider: str,
    community_id: uuid.UUID | None = None,
    contact: str = "",
) -> tuple[Order, Checkout]:
    product = P.PRODUCTS.get(sku)
    if product is None:
        raise BillingError("PRODUCT_UNKNOWN", "没有这个套餐")
    if P.plan_scope(product.plan) == "community":
        community = session.get(Community, community_id) if community_id else None
        if community is None or not can_manage_community(session, community, user_id):
            raise BillingError("CODE_NOT_ADMIN", "只有群主或管理员能给群开通", 403)
    else:
        community_id = None
    order = Order(
        user_id=user_id,
        community_id=community_id,
        sku=sku,
        plan=product.plan,
        amount_fen=product.price_fen,
        provider=provider,
        contact=contact.strip()[:100],
    )
    checkout = get_provider(provider).create(
        order
    )  # 没配置的通道在这里抛 PaymentNotConfigured
    session.add(order)
    session.flush()
    return order, checkout


def mark_paid(
    session: Session,
    order_id: uuid.UUID,
    *,
    confirmed_by: uuid.UUID | None = None,
    provider_ref: str | None = None,
) -> Entitlement | None:
    """管理员确认收款（manual）或支付回调验签通过后调用；同一订单只开通一次。"""
    order = session.exec(
        select(Order).where(Order.id == order_id).with_for_update()
    ).first()
    if order is None:
        raise BillingError("ORDER_NOT_FOUND", "找不到订单", 404)
    if order.status == "PAID":
        return None
    if order.status != "PENDING":
        raise BillingError("ORDER_STATE", "订单已取消或已退款", 409)
    product = P.PRODUCTS[order.sku]
    order.status, order.paid_at = "PAID", utc_now()
    order.confirmed_by, order.provider_ref = (
        confirmed_by,
        provider_ref or order.provider_ref,
    )
    session.add(order)
    return grant(
        session,
        plan=product.plan,
        days=product.days,
        source="payment",
        user_id=None if order.community_id else order.user_id,
        community_id=order.community_id,
        order_id=order.id,
        granted_by=confirmed_by,
    )


def cancel_order(session: Session, order_id: uuid.UUID) -> Order:
    order = session.get(Order, order_id)
    if order is None:
        raise BillingError("ORDER_NOT_FOUND", "找不到订单", 404)
    if order.status == "PENDING":
        order.status = "CANCELLED"
        session.add(order)
    return order


# ---- 用量 --------------------------------------------------------------------


def group_replies_today(session: Session, user_id: uuid.UUID) -> int:
    from app.agent.quota import local_day_bounds
    from app.messaging.models import CommunityMessage

    start, _ = local_day_bounds()
    return int(
        session.exec(
            select(func.count())
            .select_from(CommunityMessage)
            .where(
                CommunityMessage.sender_id == user_id,
                CommunityMessage.kind == "TIROS_REPLY",
                col(CommunityMessage.created_at) >= start,
            )
        ).one()
    )


def open_needs(session: Session, user_id: uuid.UUID) -> int:
    from app.agent.models import DemandRequest

    return int(
        session.exec(
            select(func.count())
            .select_from(DemandRequest)
            .where(
                DemandRequest.owner_id == user_id,
                DemandRequest.status == "OPEN",
                DemandRequest.execution_scope != "PRIVATE_SEARCH",  # 群内一次性找人不算
            )
        ).one()
    )


def needs_limit_message(limit: int) -> str:
    return f"同时进行中的需求最多 {limit} 个，先完成或暂停一个吧；会员可以放更多"


def check_open_needs(session: Session, user_id: uuid.UUID) -> None:
    limit = user_limits(session, user_id).open_needs
    if open_needs(session, user_id) >= limit:
        raise BillingError("NEEDS_LIMIT", needs_limit_message(limit), 409)
