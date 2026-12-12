"""Sign-in log (user_access_log) for the legal log-retention requirement.

Only the event, the account id, the client IP and the user agent are stored;
never passwords, tokens or the email someone typed.
"""

import uuid

from fastapi import Request
from sqlmodel import Session

from app.core.ratelimit import client_ip, user_agent
from app.models import UserAccessLog


def log_access(
    session: Session,
    request: Request | None,
    event: str,
    user_id: uuid.UUID | None,
    *,
    commit: bool = True,
) -> None:
    session.add(
        UserAccessLog(
            user_id=user_id,
            event=event,
            ip=client_ip(request) if request is not None else None,
            user_agent=user_agent(request) if request is not None else None,
        )
    )
    if commit:
        session.commit()
