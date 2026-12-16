"""API Router Aggregation.

Combines modular API routes under versioned prefixes.
"""

from fastapi import APIRouter

from app.api.routes import (
    audit,
    auth,
    health,
    integrations,
    knowledge,
    leads,
    mcp,
    members,
    organizations,
    tasks,
)

api_router = APIRouter()

# Register API v1 routes
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(members.router)
api_router.include_router(audit.router)
api_router.include_router(tasks.router)
api_router.include_router(leads.router)
api_router.include_router(knowledge.router)
api_router.include_router(integrations.router)
api_router.include_router(integrations.inbound_router)
api_router.include_router(mcp.router)
