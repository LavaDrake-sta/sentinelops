# ADR-0004: Separate liveness/readiness probes; migrations at container start

**Status:** Accepted

## Decision
- `/api/health` (liveness) never touches dependencies. The Docker `HEALTHCHECK` uses it, so a
  database outage does not cause restart loops of an otherwise healthy API.
- `/api/ready` (readiness) runs `SELECT 1` with a timeout and returns 503 on failure. Load
  balancers and the dashboard use it to report degraded state.
- The backend container runs `alembic upgrade head` before starting uvicorn.

## Portfolio simplification
Running migrations at container start is fine for a single instance. With several replicas
they would race, so in production migrations run as a separate one-off job (CI/CD step or
Kubernetes Job) before the rollout.
