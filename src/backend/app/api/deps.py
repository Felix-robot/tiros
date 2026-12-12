import hashlib
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session, col, select

from app.community.skills_models import UserApiKey
from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User

API_KEY_PREFIX = "tiros_sk_"

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token",
    auto_error=False,
)


def get_db() -> Generator[Session]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_db)]
TokenDep = Annotated[str | None, Depends(reusable_oauth2)]


def _authenticate_api_key(
    session: Session, raw_key: str, method: str
) -> User:
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    record = session.exec(
        select(UserApiKey).where(
            UserApiKey.key_hash == digest,
            col(UserApiKey.revoked_at).is_(None),
        )
    ).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "API_KEY_INVALID", "message": "API Key 无效或已吊销"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    scopes = set(record.scopes or [])
    if method.upper() not in {"GET", "HEAD", "OPTIONS"} and "write" not in scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "API_KEY_READ_ONLY", "message": "该 API Key 仅有只读权限"},
        )
    user = session.get(User, record.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    now = datetime.now(UTC)
    last = record.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if last is None or (now - last) > timedelta(seconds=60):
        record.last_used_at = now
        session.add(record)
        session.commit()
        session.refresh(user)
    return user


def get_current_user(
    request: Request,
    session: SessionDep,
    token: TokenDep = None,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> User:
    raw_api_key = (x_api_key or "").strip()
    if not raw_api_key and token and token.startswith(API_KEY_PREFIX):
        raw_api_key = token.strip()
    if raw_api_key:
        return _authenticate_api_key(session, raw_api_key, request.method)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
        token_data = TokenPayload(**payload)
        user_id = UUID(token_data.sub)
    except (InvalidTokenError, ValidationError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Could not validate credentials",
        )
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    if token_data.ver != user.token_version:
        # Signed out everywhere, or the password or email changed since this
        # token was issued.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "TOKEN_REVOKED", "message": "登录已失效，请重新登录"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_active_superuser(current_user: CurrentUser) -> User:
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    return current_user


def issue_access_token(user: User) -> str:
    """Access token carrying the account's current token version."""
    return security.create_access_token(
        user.id,
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        version=user.token_version,
    )
