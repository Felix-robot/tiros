"""会员和组织套餐（plans、权益、兑换码、订单）。

支付通道还没开（商户号在申请）：wechatpay/alipay 下单返回 503 PAYMENT_NOT_CONFIGURED，
manual 下单挂起等管理员确认；兑换码现在就能用。管理员接口只给 superuser。"""

import csv
import io
import uuid
from datetime import datetime
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import col, select

from app.api.deps import CurrentUser, SessionDep, get_current_active_superuser
from app.billing import plans as P
from app.billing import service as S
from app.billing.models import Entitlement, Order
from app.billing.providers import PaymentNotConfigured, get_provider
from app.community.models import Community, CommunityMembership
from app.community.policy import active_membership_for, can_manage_community
from app.community.service import member_count
from app.core.config import settings
from app.models import User

router = APIRouter(prefix="/billing", tags=["billing"])
admin = [Depends(get_current_active_superuser)]

CONTACT = "微信或邮件联系 Tiros 团队（设置 → 帮助中心 → 联系我们）"


def fail(error: S.BillingError) -> NoReturn:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


class ProductPublic(BaseModel):
    sku: str
    plan: str
    name: str
    price_fen: int
    days: int
    unit: str


class UserLimitsPublic(BaseModel):
    agent_runs_per_day: int
    agent_tokens_per_day: int
    group_tiro_replies_per_day: int
    open_needs: int
    stickers: int
    people_results: int


class CommunityPlanPublic(BaseModel):
    plan: str
    name: str
    max_members: int
    features: list[str]


class PlansPublic(BaseModel):
    products: list[ProductPublic]
    free: UserLimitsPublic
    plus: UserLimitsPublic
    free_group_max_members: int
    community_plans: list[CommunityPlanPublic]
    payment_enabled: bool
    contact: str


class UsagePublic(BaseModel):
    agent_runs: int
    group_tiro_replies: int
    open_needs: int


class MyPlanPublic(BaseModel):
    plan: str
    plan_name: str
    ends_at: datetime | None
    limits: UserLimitsPublic
    usage: UsagePublic


class EntitlementPublic(BaseModel):
    id: uuid.UUID
    scope: str
    user_id: uuid.UUID | None
    community_id: uuid.UUID | None
    plan: str
    plan_name: str
    starts_at: datetime
    ends_at: datetime
    source: str
    note: str
    revoked_at: datetime | None


def _ent(e: Entitlement) -> EntitlementPublic:
    return EntitlementPublic(
        **e.model_dump(), plan_name=P.PLAN_NAMES.get(e.plan, e.plan)
    )


class CommunityBillingPublic(BaseModel):
    community_id: uuid.UUID
    plans: list[EntitlementPublic]
    max_members: int
    member_count: int
    features: list[str]
    can_manage: bool


class RedeemIn(BaseModel):
    code: str = Field(min_length=4, max_length=40)
    community_id: uuid.UUID | None = None


class OrderIn(BaseModel):
    sku: str = Field(max_length=32)
    provider: Literal["manual", "wechatpay", "alipay"] = "wechatpay"
    community_id: uuid.UUID | None = None
    contact: str = Field(default="", max_length=100)


class OrderPublic(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    community_id: uuid.UUID | None
    sku: str
    plan: str
    amount_fen: int
    currency: str
    provider: str
    status: str
    contact: str
    created_at: datetime
    paid_at: datetime | None


class CheckoutPublic(BaseModel):
    order: OrderPublic
    kind: str
    message: str
    payload: dict[str, str] | None = None


def _limits(limits: P.UserLimits) -> UserLimitsPublic:
    return UserLimitsPublic(**limits.__dict__)


@router.get("/plans", response_model=PlansPublic)
def get_plans() -> Any:
    return PlansPublic(
        products=[ProductPublic(**p.__dict__) for p in P.PRODUCTS.values()],
        free=_limits(P.user_limits(P.FREE)),
        plus=_limits(P.user_limits(P.PLUS)),
        free_group_max_members=settings.COMMUNITY_DEFAULT_MAX_MEMBERS,
        community_plans=[
            CommunityPlanPublic(
                plan=p,
                name=P.PLAN_NAMES[p],
                max_members=lim.max_members,
                features=sorted(lim.features),
            )
            for p in P.COMMUNITY_PLANS
            for lim in [P.community_limits([p], 1)]
        ],
        payment_enabled=False,
        contact=CONTACT,
    )


@router.get("/me", response_model=MyPlanPublic)
def get_my_plan(session: SessionDep, current_user: CurrentUser) -> Any:
    from app.agent.quota import usage_today

    plan, ends_at = S.user_plan(session, current_user.id)
    runs, _ = usage_today(session, current_user.id)
    return MyPlanPublic(
        plan=plan,
        plan_name=P.PLAN_NAMES[plan],
        ends_at=ends_at,
        limits=_limits(P.user_limits(plan)),
        usage=UsagePublic(
            agent_runs=runs,
            group_tiro_replies=S.group_replies_today(session, current_user.id),
            open_needs=S.open_needs(session, current_user.id),
        ),
    )


@router.post("/redeem", response_model=EntitlementPublic)
def redeem_code(data: RedeemIn, session: SessionDep, current_user: CurrentUser) -> Any:
    try:
        ent = S.redeem(
            session,
            user_id=current_user.id,
            code=data.code,
            community_id=data.community_id,
        )
    except S.BillingError as error:
        session.rollback()
        fail(error)
    session.commit()
    session.refresh(ent)
    return _ent(ent)


@router.post("/orders", response_model=CheckoutPublic, status_code=201)
def create_order(data: OrderIn, session: SessionDep, current_user: CurrentUser) -> Any:
    try:
        order, checkout = S.create_order(
            session,
            user_id=current_user.id,
            sku=data.sku,
            provider=data.provider,
            community_id=data.community_id,
            contact=data.contact,
        )
    except S.BillingError as error:
        session.rollback()
        fail(error)
    except PaymentNotConfigured:
        session.rollback()
        raise HTTPException(
            status_code=503,
            detail={
                "code": "PAYMENT_NOT_CONFIGURED",
                "message": "在线支付还在开通中，现在可以用兑换码，或联系我们开通",
            },
        )
    session.commit()
    session.refresh(order)
    return CheckoutPublic(
        order=OrderPublic(**order.model_dump()),
        kind=checkout.kind,
        message=checkout.message,
        payload=checkout.payload,
    )


@router.get("/orders", response_model=list[OrderPublic])
def my_orders(session: SessionDep, current_user: CurrentUser) -> Any:
    rows = session.exec(
        select(Order)
        .where(Order.user_id == current_user.id)
        .order_by(col(Order.created_at).desc())
        .limit(50)
    ).all()
    return [OrderPublic(**o.model_dump()) for o in rows]


@router.post("/callbacks/{provider}")
async def payment_callback(provider: str, request: Request, session: SessionDep) -> Any:
    """微信支付 / 支付宝的异步通知地址（回调域名配这里）。验签由各通道实现；
    现在两个通道都没开，一律 503。验签通过后 mark_paid 开通，同一订单只开通一次。"""
    body = await request.body()
    try:
        order_id, ref = get_provider(provider).verify_callback(
            dict(request.headers), body
        )
    except PaymentNotConfigured:
        raise HTTPException(
            status_code=503,
            detail={"code": "PAYMENT_NOT_CONFIGURED", "message": "支付通道未开通"},
        )
    S.mark_paid(session, uuid.UUID(order_id), provider_ref=ref)
    session.commit()
    return {"ok": True}


def _community_for_member(
    session: SessionDep, community_id: uuid.UUID, user: User
) -> Community:
    community = session.get(Community, community_id)
    if community is None or not active_membership_for(session, community_id, user.id):
        raise HTTPException(
            status_code=404,
            detail={"code": "COMMUNITY_NOT_FOUND", "message": "找不到这个群"},
        )
    return community


@router.get("/communities/{community_id}", response_model=CommunityBillingPublic)
def community_billing(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    community = _community_for_member(session, community_id, current_user)
    limits = S.community_limits(session, community)
    return CommunityBillingPublic(
        community_id=community.id,
        plans=[_ent(e) for e in S.community_plans(session, community.id)],
        max_members=limits.max_members,
        member_count=member_count(session, community.id),
        features=sorted(limits.features),
        can_manage=can_manage_community(session, community, current_user.id),
    )


@router.get("/communities/{community_id}/members.csv")
def export_members(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Response:
    """成员导出（社团版、赛事版）：群里显示的名字、Tiros 号、身份、入群时间。不含邮箱。"""
    from app.content.service import names_for

    community = _community_for_member(session, community_id, current_user)
    if not can_manage_community(session, community, current_user.id):
        raise HTTPException(
            status_code=403,
            detail={"code": "NOT_ADMIN", "message": "只有群主或管理员能导出成员"},
        )
    if P.F_MEMBER_EXPORT not in S.community_limits(session, community).features:
        raise HTTPException(
            status_code=402,
            detail={"code": "PLAN_REQUIRED", "message": "成员导出是社团版的功能"},
        )
    rows = session.exec(
        select(CommunityMembership)
        .where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.status == "ACTIVE",
        )
        .order_by(col(CommunityMembership.joined_at))
    ).all()
    names = names_for(session, current_user.id, [m.user_id for m in rows])
    roles = {"OWNER": "群主", "MODERATOR": "管理员"}
    buf = io.StringIO()
    buf.write("﻿")  # Excel 打开不乱码
    w = csv.writer(buf)
    w.writerow(["名字", "Tiros 号", "身份", "入群时间"])
    for m in rows:
        name, page = names.get(m.user_id, ("", None))
        w.writerow(
            [
                name,
                page.handle if page else "",
                roles.get(m.role, "成员"),
                m.joined_at.strftime("%Y-%m-%d") if m.joined_at else "",
            ]
        )
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="members.csv"'},
    )


# ---- 管理员 ------------------------------------------------------------------


class GrantIn(BaseModel):
    plan: str
    days: int = Field(ge=1, le=3660)
    user_id: uuid.UUID | None = None
    email: str | None = None
    community_id: uuid.UUID | None = None
    note: str = Field(default="", max_length=200)


class CodesIn(BaseModel):
    plan: str
    days: int = Field(ge=1, le=3660)
    count: int = Field(default=1, ge=1, le=500)
    batch: str = Field(default="", max_length=64)
    valid_days: int | None = Field(default=180, ge=1, le=3660)
    custom_codes: list[str] | None = None


class CodesOut(BaseModel):
    codes: list[str]


@router.post("/admin/grants", response_model=EntitlementPublic, dependencies=admin)
def admin_grant(data: GrantIn, session: SessionDep, current_user: CurrentUser) -> Any:
    user_id = data.user_id
    if data.email and not user_id:
        user = session.exec(select(User).where(User.email == data.email)).first()
        if user is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "USER_NOT_FOUND", "message": "找不到这个邮箱的用户"},
            )
        user_id = user.id
    try:
        ent = S.grant(
            session,
            plan=data.plan,
            days=data.days,
            source="admin",
            user_id=user_id,
            community_id=data.community_id,
            granted_by=current_user.id,
            note=data.note,
        )
    except S.BillingError as error:
        session.rollback()
        fail(error)
    session.commit()
    session.refresh(ent)
    return _ent(ent)


@router.post(
    "/admin/entitlements/{entitlement_id}:revoke",
    response_model=EntitlementPublic,
    dependencies=admin,
)
def admin_revoke(entitlement_id: uuid.UUID, session: SessionDep) -> Any:
    try:
        ent = S.revoke(session, entitlement_id)
    except S.BillingError as error:
        fail(error)
    session.commit()
    session.refresh(ent)
    return _ent(ent)


@router.get(
    "/admin/entitlements", response_model=list[EntitlementPublic], dependencies=admin
)
def admin_entitlements(
    session: SessionDep,
    user_id: uuid.UUID | None = None,
    community_id: uuid.UUID | None = None,
) -> Any:
    q = select(Entitlement)
    if user_id:
        q = q.where(Entitlement.user_id == user_id)
    if community_id:
        q = q.where(Entitlement.community_id == community_id)
    rows = session.exec(q.order_by(col(Entitlement.created_at).desc()).limit(200)).all()
    return [_ent(e) for e in rows]


@router.post("/admin/codes", response_model=CodesOut, dependencies=admin)
def admin_codes(data: CodesIn, session: SessionDep, current_user: CurrentUser) -> Any:
    try:
        codes = S.generate_codes(
            session,
            plan=data.plan,
            days=data.days,
            count=data.count,
            created_by=current_user.id,
            batch=data.batch,
            valid_days=data.valid_days,
            custom_codes=data.custom_codes,
        )
    except S.BillingError as error:
        session.rollback()
        fail(error)
    session.commit()
    return CodesOut(codes=codes)


@router.get("/admin/orders", response_model=list[OrderPublic], dependencies=admin)
def admin_orders(session: SessionDep, status: str | None = "PENDING") -> Any:
    q = select(Order)
    if status:
        q = q.where(Order.status == status)
    rows = session.exec(q.order_by(col(Order.created_at).desc()).limit(200)).all()
    return [OrderPublic(**o.model_dump()) for o in rows]


@router.post(
    "/admin/orders/{order_id}:confirm", response_model=OrderPublic, dependencies=admin
)
def admin_confirm(
    order_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    try:
        S.mark_paid(session, order_id, confirmed_by=current_user.id)
    except S.BillingError as error:
        session.rollback()
        fail(error)
    session.commit()
    order = session.get(Order, order_id)
    return OrderPublic(**order.model_dump())  # type: ignore[union-attr]


@router.post(
    "/admin/orders/{order_id}:cancel", response_model=OrderPublic, dependencies=admin
)
def admin_cancel(order_id: uuid.UUID, session: SessionDep) -> Any:
    try:
        order = S.cancel_order(session, order_id)
    except S.BillingError as error:
        fail(error)
    session.commit()
    session.refresh(order)
    return OrderPublic(**order.model_dump())
