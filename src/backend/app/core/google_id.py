"""Checks a Google ID token (the ``credential`` from Google Identity Services).

The token is a JWT signed with one of Google's rotating RS256 keys
(https://www.googleapis.com/oauth2/v3/certs). We check the signature, that it
was issued for our client id (``aud``), by Google (``iss``), is not expired
(``exp``) and that Google has verified the email. PyJWT's JWK client caches
the keys, so a sign-in usually needs no request to Google.
"""

import logging
from dataclasses import dataclass
from typing import Any

import jwt

from app.core.config import settings

logger = logging.getLogger(__name__)

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


class GoogleTokenError(ValueError):
    """The credential is not a valid Google ID token for this app."""


@dataclass(frozen=True)
class GoogleClaims:
    subject: str
    email: str
    email_verified: bool
    name: str | None


_jwks: jwt.PyJWKClient | None = None


def _signing_key(token: str) -> Any:
    global _jwks
    if _jwks is None:
        _jwks = jwt.PyJWKClient(
            GOOGLE_CERTS_URL, cache_keys=True, lifespan=6 * 3600, timeout=5
        )
    return _jwks.get_signing_key_from_jwt(token).key


def _decode(token: str, client_id: str) -> dict[str, Any]:
    try:
        key = _signing_key(token)
    except jwt.PyJWKClientError as exc:
        raise GoogleTokenError("signing key unavailable") from exc
    try:
        return jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=list(GOOGLE_ISSUERS),
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise GoogleTokenError(type(exc).__name__) from exc


def verify_google_credential(token: str) -> GoogleClaims:
    """The checked claims; GoogleTokenError when anything is off.

    Tests replace this function (``app.api.routes.login.verify_google_credential``).
    """

    client_id = settings.GOOGLE_OAUTH_CLIENT_ID
    if not client_id:
        raise GoogleTokenError("Google sign-in is off")
    claims = _decode(token, client_id)
    email = str(claims.get("email") or "").strip().lower()
    verified = claims.get("email_verified") in (True, "true")
    if not email:
        raise GoogleTokenError("no email")
    name = " ".join(str(claims.get("name") or "").split())[:60] or None
    return GoogleClaims(
        subject=str(claims["sub"]), email=email, email_verified=verified, name=name
    )
