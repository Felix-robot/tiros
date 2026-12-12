"""Consent, phone binding (fake SMS) and content moderation (fake moderator)."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.compliance import moderation, phone
from app.compliance.models import ModerationFlag, UserPhone
from app.core import tencent_api
from app.core.config import settings
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email

API = settings.API_V1_STR


def _headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(client=client, email=random_email(), db=db)


def test_consent_status_and_accept(client: TestClient, db: Session) -> None:
    h = _headers(client, db)
    me = client.get(f"{API}/compliance/me", headers=h).json()
    assert me["terms_current"] == settings.TERMS_VERSION
    assert me["needs_consent"] is True
    r = client.post(f"{API}/compliance/consent", headers=h,
                    json={"version": settings.TERMS_VERSION, "cross_border": True})
    assert r.status_code == 200 and r.json()["needs_consent"] is False
    r = client.post(f"{API}/compliance/consent/anonymous",
                    json={"version": settings.TERMS_VERSION, "device_id": "dev-abc"})
    assert r.status_code == 204


def test_phone_hidden_when_off(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SMS_PROVIDER", "tencent")
    monkeypatch.setattr(settings, "TENCENT_SMS_SDK_APP_ID", None)
    h = _headers(client, db)
    assert client.get(f"{API}/compliance/me", headers=h).json()["sms_enabled"] is False
    r = client.post(f"{API}/compliance/phone/code", headers=h, json={"phone": "13800138000"})
    assert r.status_code == 404


def test_phone_bind_with_fake_sms(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SMS_PROVIDER", "fake")
    h = _headers(client, db)
    num = "139" + str(abs(hash(random_email())))[:8].rjust(8, "1")
    r = client.post(f"{API}/compliance/phone/code", headers=h, json={"phone": num})
    assert r.status_code == 200, r.text
    # second code within 60 s is refused
    r2 = client.post(f"{API}/compliance/phone/code", headers=h, json={"phone": num})
    assert r2.status_code == 429
    bad = client.post(f"{API}/compliance/phone", headers=h, json={"phone": num, "code": "000000"
                      if phone.fake_outbox["+86" + num] != "000000" else "111111"})
    assert bad.status_code == 400
    ok = client.post(f"{API}/compliance/phone", headers=h,
                     json={"phone": num, "code": phone.fake_outbox["+86" + num]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["phone_masked"] == f"{num[:3]}****{num[-4:]}"
    assert db.exec(select(UserPhone).where(UserPhone.phone_e164 == "+86" + num)).first()
    # another account cannot take the same number
    h2 = _headers(client, db)
    r3 = client.post(f"{API}/compliance/phone/code", headers=h2, json={"phone": num})
    assert r3.status_code == 409


def test_phone_normalize() -> None:
    assert phone.normalize("+86 138-0013-8000") == "+8613800138000"
    with pytest.raises(phone.PhoneError):
        phone.normalize("12345")


def test_moderation_blocks_post_and_flags_review(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "CONTENT_MODERATION", "fake")
    h = _headers(client, db)
    import uuid

    r = client.post(f"{API}/posts", headers=h,
                    json={"client_post_id": str(uuid.uuid4()), "body": "这是违规测试词", "visibility": "PUBLIC"})
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "CONTENT_BLOCKED"
    assert "社区规范" in r.text
    r = client.post(f"{API}/posts", headers=h,
                    json={"client_post_id": str(uuid.uuid4()), "body": "待复核测试词 你好", "visibility": "PUBLIC"})
    assert r.status_code == 201, r.text
    db.expire_all()
    assert db.exec(select(ModerationFlag).where(ModerationFlag.kind == "post",
                                                ModerationFlag.excerpt.contains("待复核"))).first()


def test_moderation_fail_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CONTENT_MODERATION", "tencent")

    def boom(**_: object) -> dict[str, object]:
        raise TimeoutError("slow")

    monkeypatch.setattr(tencent_api, "call", boom)
    before = moderation.stats["error"]
    assert moderation.check_text(None, "你好", kind="post").suggestion == "Pass"
    assert moderation.stats["error"] == before + 1


def test_moderation_counts_billed_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every Tencent TMS/IMS call bumps persistent Redis counters for ops/quota_watch.py."""

    from app.core import ratelimit

    store: dict[str, int] = {}

    class Pipe:
        def incr(self, k: str) -> None:
            store[k] = store.get(k, 0) + 1

        def expire(self, k: str, ttl: int) -> None:
            assert ttl == 90 * 86400

        def execute(self) -> None:
            pass

    class FakeRedis:
        def pipeline(self) -> Pipe:
            return Pipe()

    monkeypatch.setattr(settings, "CONTENT_MODERATION", "tencent")
    monkeypatch.setattr(ratelimit, "_redis", lambda: FakeRedis())
    monkeypatch.setattr(tencent_api, "call", lambda **_: {"Suggestion": "Pass"})
    moderation.check_text(None, "你好", kind="post")
    moderation.check_text(None, "再来", kind="post")
    moderation.check_image_bytes(None, b"not an image", kind="image")
    total, day = moderation.usage_keys("tms")
    assert store[total] == 2 and store[day] == 2
    assert store[moderation.usage_keys("ims")[0]] == 1
    # No Redis (inline mode): nothing counted, moderation still works.
    monkeypatch.setattr(ratelimit, "_redis", lambda: None)
    assert moderation.check_text(None, "你好", kind="post").suggestion == "Pass"


def test_moderation_off_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CONTENT_MODERATION", "off")
    assert moderation.check_text(None, "违规测试词", kind="post").suggestion == "Pass"


def test_admin_queue(client: TestClient, superuser_token_headers: dict[str, str]) -> None:
    r = client.get(f"{API}/compliance/moderation-queue", headers=superuser_token_headers)
    assert r.status_code == 200
    assert "items" in r.json()


def test_tc3_headers_shape() -> None:
    hd = tencent_api.tc3_headers(service="tms", host="tms.tencentcloudapi.com", action="TextModeration",
                                 version="2020-12-29", region="ap-guangzhou", payload="{}",
                                 now=1_765_500_000, secret_id="AKID", secret_key="k")
    assert hd["Authorization"].startswith("TC3-HMAC-SHA256 Credential=AKID/2025-12-12/tms/")
