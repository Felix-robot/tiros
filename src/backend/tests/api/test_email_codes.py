"""Emailed verification codes: sign-up (when email can be sent) and password
reset by code."""

import base64
import email
import email.policy
import logging
import uuid
from collections.abc import Generator
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlmodel import Session, select

from app import crud
from app.core import gmail, security
from app.core.config import settings
from app.core.ratelimit import reset_memory_counters
from app.email_codes import MAX_ATTEMPTS, code_email
from app.main import app
from app.models import EmailCode, User, UserCreate
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR


class Outbox:
    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        self.accept = True

    def __call__(self, **kwargs: str) -> SimpleNamespace:
        self.sent.append(kwargs)
        return SimpleNamespace(status_code=250 if self.accept else 451, error=None)

    def last_code(self, email: str) -> str:
        for mail in reversed(self.sent):
            if mail["email_to"] == email:
                return mail["subject"].rsplit(" ", 1)[-1]
        raise AssertionError(f"no mail to {email}")


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> Generator[Outbox]:
    """Email on (SMTP settings present), sign-up codes on, mail captured."""
    box = Outbox()
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "EMAILS_FROM_EMAIL", "noreply@example.com")
    monkeypatch.setattr(settings, "EMAIL_CODE_SIGNUP", True)
    monkeypatch.setattr("app.email_codes.send_email", box)
    yield box


@pytest.fixture
def email_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    monkeypatch.setattr(settings, "EMAIL_CODE_SIGNUP", True)


def signup(client: TestClient, email: str, code: str | None = None) -> object:
    body: dict[str, object] = {
        "email": email,
        "password": "password123",
        "full_name": "新同学",
        "terms_version": "2026-12-01",
        "cross_border_consent": True,
    }
    if code is not None:
        body["email_code"] = code
    return client.post(f"{API}/users/signup", json=body)


def ask(client: TestClient, email: str, purpose: str = "signup") -> object:
    return client.post(f"{API}/email-code", json={"email": email, "purpose": purpose})


def age_codes(db: Session, email: str, delta: timedelta) -> None:
    db.expire_all()
    for row in db.exec(select(EmailCode).where(EmailCode.email == email)).all():
        row.created_at -= delta
        row.expires_at -= delta
        db.add(row)
    db.commit()


@pytest.mark.usefixtures("email_off")
def test_disabled_path_unchanged(client: TestClient) -> None:
    config = client.get(f"{API}/utils/public-config").json()
    assert config["emails_enabled"] is False
    assert config["email_code_required"] is False
    email = random_email()
    r = signup(client, email)
    assert r.status_code == 200, r.text
    asked = ask(client, random_email())
    assert asked.status_code == 400 and asked.json()["code"] == "EMAILS_DISABLED"
    assert ask(client, email, "reset").status_code == 400


def test_switch_off_keeps_signup_without_code(
    client: TestClient, outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "EMAIL_CODE_SIGNUP", False)
    assert (
        client.get(f"{API}/utils/public-config").json()["email_code_required"] is False
    )
    assert signup(client, random_email()).status_code == 200
    assert outbox.sent == []


def test_signup_requires_valid_code(
    client: TestClient, db: Session, outbox: Outbox
) -> None:
    assert (
        client.get(f"{API}/utils/public-config").json()["email_code_required"] is True
    )
    email = random_email()
    missing = signup(client, email)
    assert (
        missing.status_code == 400 and missing.json()["code"] == "EMAIL_CODE_REQUIRED"
    )
    assert missing.json()["detail"] == "请填写邮箱验证码"

    sent = ask(client, email)
    assert sent.status_code == 200, sent.text
    assert sent.json()["resend_after"] == 60 and sent.json()["expires_in"] == 1800
    mail = outbox.sent[-1]
    code = outbox.last_code(email)
    assert len(code) == 6 and code.isdigit()
    assert code in mail["html_content"] and code in mail["text_content"]
    assert "30 分钟内有效，如非本人操作请忽略" in mail["text_content"]
    stored = db.exec(select(EmailCode).where(EmailCode.email == email)).one()
    assert code not in stored.code_hash

    wrong = signup(client, email, "000000" if code != "000000" else "111111")
    assert wrong.status_code == 400 and wrong.json()["code"] == "EMAIL_CODE_INVALID"
    assert "还可以再试 4 次" in wrong.json()["detail"]
    assert crud.get_user_by_email(session=db, email=email) is None

    ok = signup(client, email, code)
    assert ok.status_code == 200, ok.text
    # Used codes do not work again, and the address is now taken.
    again = signup(client, email, code)
    assert again.status_code == 400
    taken = ask(client, email)
    assert taken.status_code == 400 and taken.json()["code"] == "EMAIL_TAKEN"


def test_code_expires(client: TestClient, db: Session, outbox: Outbox) -> None:
    email = random_email()
    assert ask(client, email).status_code == 200
    code = outbox.last_code(email)
    age_codes(db, email, timedelta(minutes=31))
    expired = signup(client, email, code)
    assert expired.status_code == 400 and expired.json()["code"] == "EMAIL_CODE_EXPIRED"
    # A new code (cooldown long over) works.
    assert ask(client, email).status_code == 200
    assert signup(client, email, outbox.last_code(email)).status_code == 200


def test_attempt_cap(client: TestClient, db: Session, outbox: Outbox) -> None:
    email = random_email()
    assert ask(client, email).status_code == 200
    code = outbox.last_code(email)
    bad = "999999" if code != "999999" else "888888"
    codes = [signup(client, email, bad).json()["code"] for _ in range(MAX_ATTEMPTS)]
    assert codes[:-1] == ["EMAIL_CODE_INVALID"] * (MAX_ATTEMPTS - 1)
    assert codes[-1] == "EMAIL_CODE_LOCKED"
    locked = signup(client, email, code)
    assert locked.status_code == 400 and locked.json()["code"] == "EMAIL_CODE_LOCKED"
    assert crud.get_user_by_email(session=db, email=email) is None


def test_resend_cooldown_and_late_first_code_still_works(
    client: TestClient, db: Session, outbox: Outbox
) -> None:
    email = random_email()
    assert ask(client, email).status_code == 200
    first = outbox.last_code(email)
    soon = ask(client, email)
    assert soon.status_code == 429 and soon.json()["code"] == "EMAIL_CODE_COOLDOWN"
    assert 1 <= int(soon.headers["Retry-After"]) <= 60
    assert len(outbox.sent) == 1
    age_codes(db, email, timedelta(seconds=61))
    assert ask(client, email).status_code == 200
    second = outbox.last_code(email)
    assert second
    # The first mail may simply have arrived late: it still works after a resend.
    assert signup(client, email, first).status_code == 200


def test_failed_mail_can_be_retried(client: TestClient, outbox: Outbox) -> None:
    email = random_email()
    outbox.accept = False
    failed = ask(client, email)
    assert failed.status_code == 503 and failed.json()["code"] == "EMAIL_SEND_FAILED"
    assert failed.json()["detail"] == "验证码发送失败，请稍后再试"
    outbox.accept = True
    assert ask(client, email).status_code == 200


@pytest.mark.usefixtures("outbox")
def test_hourly_caps(monkeypatch: pytest.MonkeyPatch, db: Session) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_EMAIL_CODE_PER_EMAIL", "2/3600")
    monkeypatch.setattr(settings, "RATE_LIMIT_EMAIL_CODE_PER_IP", "3/3600")
    reset_memory_counters()
    try:
        remote = TestClient(app, client=("11.22.33.77", 50000))
        email = random_email()
        assert ask(remote, email).status_code == 200
        age_codes(db, email, timedelta(seconds=61))
        assert ask(remote, email).status_code == 200
        age_codes(db, email, timedelta(seconds=61))
        capped = ask(remote, email)
        assert capped.status_code == 429 and capped.json()["code"] == "RATE_LIMITED"
        # The IP cap (3 counted so far) stops other addresses too.
        assert ask(remote, random_email()).status_code == 429
    finally:
        reset_memory_counters()


def test_reset_by_code_does_not_reveal_accounts(
    client: TestClient, db: Session, outbox: Outbox
) -> None:
    email, password = random_email(), random_lower_string()
    user = crud.create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    version = user.token_version
    unknown = random_email()
    known_reply = ask(client, email, "reset")
    unknown_reply = ask(client, unknown, "reset")
    assert known_reply.status_code == unknown_reply.status_code == 200
    assert known_reply.json() == unknown_reply.json()
    assert [m["email_to"] for m in outbox.sent] == [email]
    # Cooldown applies the same way to unregistered addresses.
    assert ask(client, unknown, "reset").status_code == 429
    assert ask(client, email, "reset").status_code == 429

    code = outbox.last_code(email)
    body = {"email": unknown, "code": code, "new_password": "brand-new-pass"}
    assert client.post(f"{API}/password-reset/code", json=body).status_code == 400

    bad = "000000" if code != "000000" else "111111"
    body = {"email": email, "code": bad, "new_password": "brand-new-pass"}
    wrong = client.post(f"{API}/password-reset/code", json=body)
    assert wrong.status_code == 400 and wrong.json()["code"] == "EMAIL_CODE_INVALID"

    body["code"] = code
    done = client.post(f"{API}/password-reset/code", json=body)
    assert done.status_code == 200, done.text
    db.expire_all()
    fresh = db.get(User, user.id)
    assert fresh is not None
    assert security.verify_password("brand-new-pass", fresh.hashed_password)[0]
    assert fresh.token_version == version + 1
    assert client.post(f"{API}/password-reset/code", json=body).status_code == 400


def test_mail_is_plain_chinese_without_tracking() -> None:
    subject, html, text = code_email("123456", "signup")
    assert subject == "Tiros 验证码 123456"
    assert "123456" in html and "注册 Tiros" in html and "Tiros" in text
    assert "30 分钟内有效，如非本人操作请忽略" in html
    assert "<img" not in html and "http" not in html.replace("http-equiv", "")


# Gmail API transport ---------------------------------------------------------


class FakeGoogle:
    """Stands in for httpx.post against Google's token and send endpoints."""

    def __init__(self) -> None:
        self.token_calls = 0
        self.sends: list[dict[str, object]] = []
        self.send_status: list[int] = []
        self.token_status = 200

    def __call__(self, url: str, **kwargs: object) -> httpx.Response:
        request = httpx.Request("POST", url)
        if url == gmail.TOKEN_URL:
            self.token_calls += 1
            if self.token_status != 200:
                return httpx.Response(
                    self.token_status, json={"error": "invalid_grant"}, request=request
                )
            return httpx.Response(
                200,
                json={"access_token": f"tok{self.token_calls}", "expires_in": 3599},
                request=request,
            )
        assert url == gmail.SEND_URL
        assert kwargs["timeout"] == 15.0
        self.sends.append(kwargs)
        status = self.send_status.pop(0) if self.send_status else 200
        return httpx.Response(status, json={"id": "m1"}, request=request)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Generator[FakeGoogle]:
    fake = FakeGoogle()
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    monkeypatch.setattr(settings, "EMAILS_FROM_EMAIL", "hello@tiros.example")
    monkeypatch.setattr(settings, "MAIL_TRANSPORT", "gmail_api")
    monkeypatch.setattr(settings, "GMAIL_CLIENT_ID", "client-id")
    monkeypatch.setattr(settings, "GMAIL_CLIENT_SECRET", SecretStr("very-secret"))
    monkeypatch.setattr(settings, "GMAIL_REFRESH_TOKEN", SecretStr("refresh-secret"))
    monkeypatch.setattr(settings, "EMAIL_CODE_SIGNUP", True)
    monkeypatch.setattr("app.core.gmail.httpx.post", fake)
    gmail.reset_token_cache()
    yield fake
    gmail.reset_token_cache()


def sent_mime(call: dict[str, object]) -> email.message.Message:
    raw = str(call["json"]["raw"])  # type: ignore[index]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


@pytest.mark.usefixtures("google")
def test_gmail_enabled_only_when_fully_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert settings.emails_enabled is True
    monkeypatch.setattr(settings, "GMAIL_REFRESH_TOKEN", None)
    assert settings.emails_enabled is False
    monkeypatch.setattr(settings, "MAIL_TRANSPORT", "smtp")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    assert settings.emails_enabled is True


def test_gmail_sends_code_and_caches_token(
    client: TestClient, google: FakeGoogle
) -> None:
    first, second = random_email(), random_email()
    assert ask(client, first).status_code == 200
    assert ask(client, second).status_code == 200
    assert google.token_calls == 1
    assert len(google.sends) == 2
    assert google.sends[0]["headers"] == {"Authorization": "Bearer tok1"}
    mime = sent_mime(google.sends[0])
    assert mime["To"] == first
    assert "Tiros" in mime["From"] and "hello@tiros.example" in mime["From"]
    code = str(mime["Subject"]).rsplit(" ", 1)[-1]
    assert str(mime["Subject"]).startswith("Tiros 验证码")
    text = mime.get_body(preferencelist=("plain",))
    assert text is not None and code in text.get_content()
    assert signup(client, first, code).status_code == 200


def test_gmail_refreshes_once_on_401(client: TestClient, google: FakeGoogle) -> None:
    google.send_status = [401, 200]
    assert ask(client, random_email()).status_code == 200
    assert google.token_calls == 2 and len(google.sends) == 2
    assert google.sends[1]["headers"] == {"Authorization": "Bearer tok2"}
    google.send_status = [401, 401]
    failed = ask(client, random_email())
    assert failed.status_code == 503


def test_gmail_failure_is_reported_and_frees_the_cooldown(
    client: TestClient, google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    email_to = random_email()
    google.token_status = 400
    with caplog.at_level(logging.INFO):
        failed = ask(client, email_to)
    assert failed.status_code == 503
    assert failed.json()["detail"] == "验证码发送失败，请稍后再试"
    assert "invalid_grant" in caplog.text
    for secret in ("very-secret", "refresh-secret", "client-id"):
        assert secret not in caplog.text
    google.token_status = 200
    assert ask(client, email_to).status_code == 200


def test_gmail_reset_failure_frees_the_cooldown(
    client: TestClient, db: Session, google: FakeGoogle
) -> None:
    address = random_email()
    crud.create_user(
        session=db, user_create=UserCreate(email=address, password="password123")
    )
    google.send_status = [500]
    # Same answer as for any address; the background send fails and the code
    # is dropped, so asking again is not held back by the resend wait.
    assert ask(client, address, "reset").status_code == 200
    assert ask(client, address, "reset").status_code == 200
    assert len(google.sends) == 2


def test_earlier_code_still_works_after_resend(db: Session) -> None:
    """A mail that arrives late must still work after the user asked again (12-12)."""
    from app import email_codes as ec

    email = f"late-{uuid.uuid4().hex[:8]}@example.com"
    first, code1 = ec.issue_code(db, email, "signup")
    first.created_at = first.created_at - timedelta(seconds=120)
    db.add(first)
    db.commit()
    second, code2 = ec.issue_code(db, email, "signup")
    if code1 == code2:
        return
    row = ec.check_code(db, email, "signup", code1)
    assert row.id == first.id
    db.commit()
    db.refresh(second)
    assert second.consumed_at is not None


def test_tencent_ses_used_first_and_gmail_is_fallback(
    client: TestClient, outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import tencent_ses

    sent: list[dict[str, str]] = []
    monkeypatch.setattr(tencent_ses, "enabled", lambda: True)
    monkeypatch.setattr(
        tencent_ses, "send_code", lambda to, subject, data: sent.append(data)
    )
    email = random_email()
    assert ask(client, email).status_code == 200
    assert len(sent) == 1 and len(sent[0]["code"]) == 6
    assert outbox.sent == [] or all(email not in str(m) for m in outbox.sent)

    def boom(*_: object) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(tencent_ses, "send_code", boom)
    other = random_email()
    assert ask(client, other).status_code == 200
    assert outbox.last_code(other)


def test_tencent_ses_signature_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import tencent_ses

    monkeypatch.setattr(settings, "TENCENT_SES_SECRET_ID", "AKIDtest")
    monkeypatch.setattr(settings, "TENCENT_SES_SECRET_KEY", SecretStr("k"))
    h = tencent_ses._headers("SendEmail", "{}", 1_765_500_000)
    assert h["Authorization"].startswith("TC3-HMAC-SHA256 Credential=AKIDtest/")
    assert h["X-TC-Action"] == "SendEmail" and h["X-TC-Version"] == "2020-10-02"
