"""A valid agent token still has a request budget."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient, Response

from app.core.config import Settings
from tests.integration.factories import metrics_batch
from tests.integration.test_ingestion import issue_token, new_server

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(settings: Settings) -> Settings:
    settings.agent_requests_per_minute = 2
    return settings


async def test_agent_over_its_budget_gets_429_and_others_are_unaffected(api: AsyncClient) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    noisy = await issue_token(api, (await new_server(api, "noisy"))["id"])
    quiet = await issue_token(api, (await new_server(api, "quiet"))["id"])

    async def post(token: str, seconds_ago: int, machine: str) -> Response:
        return await api.post(
            "/api/agent/v1/metrics",
            json=metrics_batch([now - timedelta(seconds=seconds_ago)], machine_id=machine),
            headers={"Authorization": f"Bearer {token}"},
        )

    assert (await post(noisy, 30, "machine-noisy-0001")).status_code == 202
    assert (await post(noisy, 20, "machine-noisy-0001")).status_code == 202
    limited = await post(noisy, 10, "machine-noisy-0001")
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1

    assert (await post(quiet, 10, "machine-quiet-0001")).status_code == 202
