from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from pydantic.networks import EmailStr

from app.api.deps import get_current_active_superuser
from app.core.config import settings
from app.models import Message
from app.utils import generate_test_email, send_email

router = APIRouter(prefix="/utils", tags=["utils"])


class PublicConfig(BaseModel):
    """What the app may offer; public, no sign-in needed."""

    emails_enabled: bool
    # Sign-up needs an emailed code (also: 忘记密码 works by code).
    email_code_required: bool
    web_search_enabled: bool
    web_search_daily_limit: int
    pa_share_enabled: bool
    # Google sign-in: the OAuth web client id, null when it is off.
    google_client_id: str | None = None


@router.get("/public-config", response_model=PublicConfig)
def public_config(response: Response) -> PublicConfig:
    response.headers["Cache-Control"] = "public, max-age=300"
    web_search_enabled = settings.WEB_SEARCH_PROVIDER == "fake" or (
        settings.WEB_SEARCH_PROVIDER == "bocha" and bool(settings.BOCHA_API_KEY)
    )
    return PublicConfig(
        emails_enabled=settings.emails_enabled,
        email_code_required=settings.email_code_required,
        web_search_enabled=web_search_enabled,
        web_search_daily_limit=settings.WEB_SEARCH_DAILY_LIMIT,
        pa_share_enabled=settings.PA_SHARE_ENABLED,
        google_client_id=settings.GOOGLE_OAUTH_CLIENT_ID or None,
    )


@router.post(
    "/test-email/",
    dependencies=[Depends(get_current_active_superuser)],
    status_code=201,
)
def test_email(email_to: EmailStr) -> Message:
    """
    Test emails.
    """
    email_data = generate_test_email(email_to=email_to)
    send_email(
        email_to=email_to,
        subject=email_data.subject,
        html_content=email_data.html_content,
    )
    return Message(message="Test email sent")


@router.get("/health-check/")
async def health_check() -> bool:
    return True
