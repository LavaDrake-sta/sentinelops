from fastapi import APIRouter, Depends

from app.api import install
from app.api.agent import routes as agent_routes
from app.api.v1 import (
    agents,
    alerts,
    auth,
    fleet_agents,
    health,
    incidents,
    live,
    recovery,
    security,
    servers,
    telemetry,
)
from app.auth.deps import current_user

api_router = APIRouter()
# Probes are unversioned: orchestrators (Docker, Kubernetes) call fixed paths.
api_router.include_router(health.router)
api_router.include_router(install.router)
# Sign-in itself is public; everything else under /v1 needs a signed-in user (viewer or
# more). Routes that change something ask for operator or admin on top of this.
api_router.include_router(auth.router)
signed_in = [Depends(current_user)]
for module in (servers, agents, fleet_agents, telemetry, alerts, incidents, security, recovery):
    api_router.include_router(module.router, dependencies=signed_in)
api_router.include_router(live.router)  # checks the session cookie in the handshake
api_router.include_router(agent_routes.router)
