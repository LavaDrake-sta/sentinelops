import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration


async def test_ready_against_real_postgres(client: AsyncClient) -> None:
    response = await client.get("/api/ready")

    assert response.status_code == 200, response.text
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
