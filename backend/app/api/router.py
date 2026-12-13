from fastapi import APIRouter

from app.api import install
from app.api.agent import routes as agent_routes
from app.api.v1 import agents, alerts, health, incidents, live, security, servers, telemetry

api_router = APIRouter()
# Probes are unversioned: orchestrators (Docker, Kubernetes) call fixed paths.
api_router.include_router(health.router)
api_router.include_router(install.router)
api_router.include_router(servers.router)
api_router.include_router(agents.router)
api_router.include_router(telemetry.router)
api_router.include_router(alerts.router)
api_router.include_router(incidents.router)
api_router.include_router(security.router)
api_router.include_router(live.router)
api_router.include_router(agent_routes.router)
