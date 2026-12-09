from fastapi import APIRouter

from app.api.v1 import health, servers

api_router = APIRouter()
# Probes are unversioned: orchestrators (Docker, Kubernetes) call fixed paths.
api_router.include_router(health.router)
api_router.include_router(servers.router)
