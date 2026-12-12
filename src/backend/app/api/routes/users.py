import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlmodel import col, delete, func, select

from app import crud
from app.access_log import log_access
from app.agent.models import utc_now
from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_current_active_superuser,
    issue_access_token,
)
from app.core.config import settings
from app.core.ratelimit import client_ip, rate_limit
from app.core.security import get_password_hash, verify_password
from app.email_codes import check_code
from app.models import (
    Item,
    Message,
    PasswordUpdated,
    UpdatePassword,
    User,
    UserCreate,
    UserMeUpdated,
    UserPublic,
    UserRegister,
    UsersPublic,
    UserUpdate,
    UserUpdateMe,
)
from app.users_cleanup import deactivate_account
from app.utils import generate_new_account_email, send_email

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "/",
    dependencies=[Depends(get_current_active_superuser)],
    response_model=UsersPublic,
)
def read_users(session: SessionDep, skip: int = 0, limit: int = 100) -> Any:
    """
    Retrieve users.
    """

    count_statement = select(func.count()).select_from(User)
    count = session.exec(count_statement).one()

    statement = (
        select(User).order_by(col(User.created_at).desc()).offset(skip).limit(limit)
    )
    users = session.exec(statement).all()

    users_public = [UserPublic.model_validate(user) for user in users]
    return UsersPublic(data=users_public, count=count)


@router.post(
    "/", dependencies=[Depends(get_current_active_superuser)], response_model=UserPublic
)
def create_user(*, session: SessionDep, user_in: UserCreate) -> Any:
    """
    Create new user.
    """
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )

    user = crud.create_user(session=session, user_create=user_in)
    if settings.emails_enabled and user_in.email:
        email_data = generate_new_account_email(
            email_to=user_in.email, username=user_in.email, password=user_in.password
        )
        send_email(
            email_to=user_in.email,
            subject=email_data.subject,
            html_content=email_data.html_content,
        )
    return user


@router.patch("/me", response_model=UserMeUpdated)
def update_user_me(
    *, session: SessionDep, user_in: UserUpdateMe, current_user: CurrentUser
) -> Any:
    """
    Update own user.

    Changing the email needs ``current_password`` (400 when wrong) and signs
    out every other device; the response then carries a fresh access token.
    """

    user_data = user_in.model_dump(exclude_unset=True, exclude={"current_password"})
    email_changed = bool(user_in.email) and user_in.email != current_user.email
    if user_in.email is None:
        user_data.pop("email", None)
    if email_changed:
        if not user_in.current_password:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "CURRENT_PASSWORD_REQUIRED",
                    "message": "修改邮箱需要输入当前密码",
                },
            )
        verified, _ = verify_password(
            user_in.current_password, current_user.hashed_password
        )
        if not verified:
            raise HTTPException(status_code=400, detail="Incorrect password")
        existing_user = crud.get_user_by_email(
            session=session, email=str(user_in.email)
        )
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )
        current_user.token_version += 1
    current_user.sqlmodel_update(user_data)
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    result = UserMeUpdated.model_validate(current_user, from_attributes=True)
    if email_changed:
        result.access_token = issue_access_token(current_user)
    return result


@router.patch("/me/password", response_model=PasswordUpdated)
def update_password_me(
    *, session: SessionDep, body: UpdatePassword, current_user: CurrentUser
) -> Any:
    """
    Update own password.

    Every other device is signed out; this one keeps working with the
    returned access token.
    """
    verified, _ = verify_password(body.current_password, current_user.hashed_password)
    if not verified:
        raise HTTPException(status_code=400, detail="Incorrect password")
    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=400, detail="New password cannot be the same as the current one"
        )
    hashed_password = get_password_hash(body.new_password)
    current_user.hashed_password = hashed_password
    current_user.token_version += 1
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return PasswordUpdated(
        message="Password updated successfully",
        access_token=issue_access_token(current_user),
    )


@router.post("/me/sessions:revoke", status_code=204)
def revoke_my_sessions(
    request: Request, session: SessionDep, current_user: CurrentUser
) -> Response:
    """
    退出所有设备: every access token issued so far, including the caller's,
    stops working.
    """
    current_user.token_version += 1
    session.add(current_user)
    log_access(session, request, "LOGOUT_ALL", current_user.id)
    return Response(status_code=204)


@router.get("/me", response_model=UserPublic)
def read_user_me(current_user: CurrentUser) -> Any:
    """
    Get current user.
    """
    return current_user


@router.delete("/me", response_model=Message)
def delete_user_me(
    request: Request, session: SessionDep, current_user: CurrentUser
) -> Any:
    """
    Delete own user.
    """
    if current_user.is_superuser:
        raise HTTPException(
            status_code=403, detail="Super users are not allowed to delete themselves"
        )
    user_id = current_user.id
    deactivate_account(session, current_user)
    log_access(session, request, "DEACTIVATE", user_id)
    return Message(message="User deleted successfully")


@router.post("/signup", response_model=UserPublic)
def register_user(request: Request, session: SessionDep, user_in: UserRegister) -> Any:
    """
    Create new user without the need to be logged in.

    ``terms_version`` (the accepted user agreement and privacy policy) and
    ``cross_border_consent`` (must be true) are recorded with timestamps.
    While the server can send email (public-config ``email_code_required``),
    ``email_code`` must be a valid code from ``/email-code`` (purpose signup).
    """
    rate_limit("signup:ip", client_ip(request), settings.RATE_LIMIT_SIGNUP_PER_IP)
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system",
        )
    code_row = None
    if settings.email_code_required:
        if not (user_in.email_code or "").strip():
            raise HTTPException(
                status_code=400,
                detail={"code": "EMAIL_CODE_REQUIRED", "message": "请填写邮箱验证码"},
            )
        code_row = check_code(
            session, str(user_in.email), "signup", user_in.email_code or ""
        )
    user_create = UserCreate.model_validate(
        user_in.model_dump(
            exclude={"terms_version", "cross_border_consent", "email_code"}
        )
    )
    now = utc_now()
    user = User.model_validate(
        user_create,
        update={
            "hashed_password": get_password_hash(user_create.password),
            "terms_version": user_in.terms_version,
            "terms_accepted_at": now,
            "cross_border_consent_at": now,
        },
    )
    session.add(user)
    if code_row is not None:
        session.add(code_row)
    session.commit()
    session.refresh(user)
    log_access(session, request, "REGISTER", user.id)
    session.refresh(user)
    return user


@router.get("/{user_id}", response_model=UserPublic)
def read_user_by_id(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """
    Get a specific user by id.
    """
    user = session.get(User, user_id)
    if user == current_user:
        return user
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="The user doesn't have enough privileges",
        )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch(
    "/{user_id}",
    dependencies=[Depends(get_current_active_superuser)],
    response_model=UserPublic,
)
def update_user(
    *,
    session: SessionDep,
    user_id: uuid.UUID,
    user_in: UserUpdate,
) -> Any:
    """
    Update a user.
    """

    db_user = session.get(User, user_id)
    if not db_user:
        raise HTTPException(
            status_code=404,
            detail="The user with this id does not exist in the system",
        )
    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != user_id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )
    if user_in.password or (user_in.email and user_in.email != db_user.email):
        # An admin reset of the password or email signs the user out everywhere.
        db_user.token_version += 1

    db_user = crud.update_user(session=session, db_user=db_user, user_in=user_in)
    return db_user


@router.delete("/{user_id}", dependencies=[Depends(get_current_active_superuser)])
def delete_user(
    session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> Message:
    """
    Delete a user.
    """
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user == current_user:
        raise HTTPException(
            status_code=403, detail="Super users are not allowed to delete themselves"
        )
    statement = delete(Item).where(col(Item.owner_id) == user_id)
    session.exec(statement)
    session.delete(user)
    session.commit()
    return Message(message="User deleted successfully")
