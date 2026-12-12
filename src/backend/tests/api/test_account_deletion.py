"""注销账号：组队卡、外部登录、手机号、同意记录、个人会员、收藏表情在注销时立即处理。"""

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import utc_now
from app.billing.models import Entitlement
from app.community.org_models import TeamCard
from app.compliance.models import ConsentRecord, PhoneCode, UserPhone
from app.core.config import settings
from app.models import User, UserIdentity
from tests.community.test_communities import authenticated_user, create_community

API = settings.API_V1_STR


def test_deactivation_clears_cards_identities_phone_and_plans(
    client: TestClient, db: Session
) -> None:
    user, headers = authenticated_user(client, db)
    other, other_headers = authenticated_user(client, db)
    uid = user.id
    community = create_community(client, other_headers)
    cid = uuid.UUID(str(community["id"]))
    now = utc_now()

    mine = TeamCard(community_id=cid, user_id=uid, skills="前端")
    theirs = TeamCard(
        community_id=cid,
        user_id=other.id,
        skills="后端",
        applicants=[
            {"user_id": str(uid), "at": now.isoformat()},
            {"user_id": str(uuid.uuid4()), "at": now.isoformat()},
        ],
    )
    db.add(mine)
    db.add(theirs)
    db.add(UserIdentity(user_id=uid, provider="google", subject=f"sub-{uid.hex}"))
    db.add(UserPhone(user_id=uid, phone_e164=f"+86138{uid.int % 10**8:08d}"))
    db.add(
        PhoneCode(
            user_id=uid,
            phone_e164="+8613800000000",
            code_hash="x",
            expires_at=now + timedelta(minutes=5),
        )
    )
    db.add(ConsentRecord(user_id=uid, version="2026-12-11"))
    ent = Entitlement(
        scope="user",
        user_id=uid,
        plan="pro",
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=30),
        source="admin",
    )
    db.add(ent)
    db.commit()
    mine_id, theirs_id, ent_id = mine.id, theirs.id, ent.id

    assert client.delete(f"{API}/users/me", headers=headers).status_code == 200
    db.expire_all()

    assert db.get(TeamCard, mine_id) is None
    remaining = db.get(TeamCard, theirs_id)
    assert remaining is not None
    assert [a["user_id"] for a in remaining.applicants] != [] and str(uid) not in [
        a["user_id"] for a in remaining.applicants
    ]
    assert db.exec(select(UserIdentity).where(UserIdentity.user_id == uid)).all() == []
    assert db.exec(select(UserPhone).where(UserPhone.user_id == uid)).all() == []
    assert db.exec(select(PhoneCode).where(PhoneCode.user_id == uid)).all() == []
    assert (
        db.exec(select(ConsentRecord).where(ConsentRecord.user_id == uid)).all() == []
    )
    revoked = db.get(Entitlement, ent_id)
    assert revoked is not None and revoked.revoked_at is not None
    stored = db.get(User, uid)
    assert stored is not None and not stored.is_active
    assert stored.deactivated_at is not None
