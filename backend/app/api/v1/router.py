from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    agents,
    analytics,
    auth,
    calls,
    campaigns,
    health,
    integrations,
    knowledge,
    leads,
    memory,
    providers,
    public_widget,
    sandbox,
    tools,
    webhooks,
    ws,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(providers.router)
api_v1_router.include_router(integrations.router)
api_v1_router.include_router(agents.router)
api_v1_router.include_router(public_widget.router)
api_v1_router.include_router(sandbox.router)
api_v1_router.include_router(calls.router)
api_v1_router.include_router(leads.router)
api_v1_router.include_router(campaigns.router)
api_v1_router.include_router(analytics.router)
api_v1_router.include_router(knowledge.router)
api_v1_router.include_router(memory.router)
api_v1_router.include_router(tools.router)
api_v1_router.include_router(webhooks.router)
api_v1_router.include_router(ws.router)
