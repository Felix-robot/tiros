from fastapi import APIRouter

from app.api.routes import (
    agent,
    agent_definitions,
    analytics,
    billing,
    communities,
    contacts,
    content,
    content_moderation,
    delegations,
    following_feed,
    follows,
    items,
    learning,
    login,
    marketplace,
    media,
    messaging,
    notifications,
    ops,
    org,
    pa_shares,
    persona,
    privacy,
    private,
    public_profiles,
    search,
    stickers,
    users,
    utils,
)
from app.core.config import settings

api_router = APIRouter()
api_router.include_router(agent.router)
api_router.include_router(agent_definitions.router)
api_router.include_router(analytics.router)
api_router.include_router(billing.router)
api_router.include_router(communities.router)
api_router.include_router(contacts.router)
api_router.include_router(content.router)
api_router.include_router(content_moderation.router)
api_router.include_router(media.router)
api_router.include_router(stickers.router)
api_router.include_router(public_profiles.router)
api_router.include_router(follows.router)
api_router.include_router(following_feed.router)
api_router.include_router(privacy.router)
api_router.include_router(search.router)
api_router.include_router(delegations.router)
api_router.include_router(marketplace.router)
api_router.include_router(pa_shares.router)
api_router.include_router(persona.router)
api_router.include_router(messaging.router)
api_router.include_router(notifications.router)
api_router.include_router(ops.router)
api_router.include_router(org.router)
api_router.include_router(learning.router)
api_router.include_router(login.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(items.router)


if settings.FASTAPI_ENV == "development":
    api_router.include_router(private.router)

from app.api.routes import compliance, integrations  # noqa: E402

api_router.include_router(compliance.router)
api_router.include_router(integrations.router)
