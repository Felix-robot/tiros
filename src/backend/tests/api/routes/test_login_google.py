"""POST /login/google (Google Identity Services ID token) with a mocked verifier,
plus the verifier's own checks against a locally signed token."""

import time
import uuid
from collections.abc import Generator
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core import google_id
from app.core.config import settings
from app.core.google_id import GoogleClaims, GoogleTokenError
from app.crud import create_user
from app.models import User, UserCreate, UserIdentity
from tests.utils.utils import random_email

URL = f"{settings.API_V1_STR}/login/google"
CLIENT_ID = "1234-test.apps.googleusercontent.com"
CRED = "x" * 40


@pytest.fixture
def google_on(monkeypatch: pytest.MonkeyPatch) -> Generator[dict[str, Any]]:
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", CLIENT_ID)
    current: dict[str, Any] = {}

    def fake_verify(token: str) -> GoogleClaims:
        if token == "bad" * 10:
            raise GoogleTokenError("bad signature")
        return current["claims"]

    monkeypatch.setattr("app.api.routes.login.verify_google_credential", fake_verify)
    yield current


def _claims(
    email: str, *, verified: bool = True, sub: str | None = None
) -> GoogleClaims:
    return GoogleClaims(
        subject=sub or uuid.uuid4().hex,
        email=email,
        email_verified=verified,
        name="Ada Lovelace",
    )


def test_off_without_client_id(client: TestClient) -> None:
    assert not settings.GOOGLE_OAUTH_CLIENT_ID
    r = client.post(URL, json={"credential": CRED})
    assert r.status_code == 404
    assert (
        client.get(f"{settings.API_V1_STR}/utils/public-config").json()[
            "google_client_id"
        ]
        is None
    )


@pytest.mark.usefixtures("google_on")
def test_public_config_exposes_client_id(client: TestClient) -> None:
    r = client.get(f"{settings.API_V1_STR}/utils/public-config")
    assert r.json()["google_client_id"] == CLIENT_ID


def test_new_account_needs_consent_then_is_created(
    client: TestClient, db: Session, google_on: dict[str, Any]
) -> None:
    email = random_email()
    google_on["claims"] = _claims(email)
    first = client.post(URL, json={"credential": CRED})
    assert first.status_code == 200
    body = first.json()
    assert body["needs_consent"] is True and body["access_token"] is None
    assert body["email"] == email and body["name"] == "Ada Lovelace"
    assert db.exec(select(User).where(User.email == email)).first() is None

    half = client.post(URL, json={"credential": CRED, "terms_version": "2026-12-11"})
    assert half.json()["needs_consent"] is True

    done = client.post(
        URL,
        json={
            "credential": CRED,
            "terms_version": "2026-12-11",
            "cross_border_consent": True,
        },
    )
    assert done.status_code == 200
    body = done.json()
    assert body["access_token"] and body["created"] is True
    user = db.exec(select(User).where(User.email == email)).one()
    assert user.full_name == "Ada Lovelace"
    assert user.terms_version == "2026-12-11"
    assert user.terms_accepted_at and user.cross_border_consent_at
    me = client.get(
        f"{settings.API_V1_STR}/users/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me.status_code == 200 and me.json()["email"] == email

    # Next time the Google subject alone finds the account, no consent asked.
    again = client.post(URL, json={"credential": CRED})
    assert again.json()["access_token"] and again.json()["created"] is False


def test_existing_email_account_is_linked(
    client: TestClient, db: Session, google_on: dict[str, Any]
) -> None:
    email = random_email()
    user = create_user(
        session=db, user_create=UserCreate(email=email, password="password123")
    )
    sub = uuid.uuid4().hex
    google_on["claims"] = GoogleClaims(
        subject=sub, email=email, email_verified=True, name=None
    )
    r = client.post(URL, json={"credential": CRED})
    assert r.status_code == 200 and r.json()["access_token"]
    db.expire_all()
    identity = db.exec(select(UserIdentity).where(UserIdentity.subject == sub)).one()
    assert identity.user_id == user.id and identity.provider == "google"
    # The Google account's email changes later: the subject still finds the user.
    google_on["claims"] = GoogleClaims(
        subject=sub, email=random_email(), email_verified=True, name=None
    )
    r = client.post(URL, json={"credential": CRED})
    assert r.json()["access_token"] and r.json()["created"] is False


def test_rejects_bad_token_and_unverified_email(
    client: TestClient, google_on: dict[str, Any]
) -> None:
    r = client.post(URL, json={"credential": "bad" * 10})
    assert r.status_code == 400 and r.json()["code"] == "GOOGLE_TOKEN_INVALID"
    google_on["claims"] = _claims(random_email(), verified=False)
    r = client.post(URL, json={"credential": CRED})
    assert r.status_code == 400 and r.json()["code"] == "GOOGLE_EMAIL_UNVERIFIED"


def test_inactive_account_is_refused(
    client: TestClient, db: Session, google_on: dict[str, Any]
) -> None:
    email = random_email()
    user = create_user(
        session=db, user_create=UserCreate(email=email, password="password123")
    )
    user.is_active = False
    db.add(user)
    db.commit()
    google_on["claims"] = _claims(email)
    r = client.post(URL, json={"credential": CRED})
    assert r.status_code == 400 and r.json()["code"] == "ACCOUNT_INACTIVE"


# ---- the verifier itself (signature, aud, iss, exp, email_verified) ----


@pytest.fixture
def signer(monkeypatch: pytest.MonkeyPatch) -> Any:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(google_id, "_signing_key", lambda _token: key.public_key())

    def sign(**overrides: Any) -> str:
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "1099",
            "email": "Ada@Example.com",
            "email_verified": True,
            "name": "Ada  Lovelace",
            "iat": now,
            "exp": now + 3600,
        }
        claims.update(overrides)
        return jwt.encode(claims, key, algorithm="RS256")

    return sign


def test_verifier_accepts_good_token(signer: Any) -> None:
    claims = google_id.verify_google_credential(signer())
    assert claims == GoogleClaims("1099", "ada@example.com", True, "Ada Lovelace")


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-else.apps.googleusercontent.com"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 600},
    ],
)
def test_verifier_rejects(signer: Any, overrides: dict[str, Any]) -> None:
    with pytest.raises(GoogleTokenError):
        google_id.verify_google_credential(signer(**overrides))


def test_verifier_reports_unverified_email(signer: Any) -> None:
    claims = google_id.verify_google_credential(signer(email_verified=False))
    assert claims.email_verified is False
