"""Request-size limit and rate limits on the public agent endpoints."""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.core.ratelimit import KeyedBuckets


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_bucket_allows_capacity_then_asks_to_wait_and_refills() -> None:
    clock = FakeClock()
    buckets = KeyedBuckets(3, 60, clock=clock)  # 3 per minute = one every 20 s

    assert [buckets.take("a") for _ in range(3)] == [0, 0, 0]
    assert buckets.take("a") == 20
    assert buckets.take("b") == 0  # keys are independent

    clock.now += 20
    assert buckets.take("a") == 0
    assert buckets.blocked_for("a") == 20


def test_bucket_tracks_a_bounded_number_of_keys() -> None:
    buckets = KeyedBuckets(1, 60, max_keys=2, clock=FakeClock())
    for key in ("a", "b", "c"):
        buckets.take(key)
    # "a" was evicted as least recently seen: it starts again with a full bucket.
    assert buckets.take("a") == 0
    assert len(buckets._buckets) == 2


@pytest.fixture
def settings(settings: Settings) -> Settings:
    settings.max_request_body_bytes = 64 * 1024
    settings.auth_failures_per_ip = 3
    return settings


async def test_announced_oversized_body_is_refused_before_reading(client: AsyncClient) -> None:
    response = await client.post(
        "/api/agent/v1/metrics",
        content=b"x" * (64 * 1024 + 1),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert response.headers["X-Request-ID"]


async def test_streamed_oversized_body_is_cut_off(client: AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(20):
            yield b"x" * 8192  # no Content-Length: sent chunked

    response = await client.post(
        "/api/agent/v1/metrics", content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


async def test_ip_is_locked_out_after_repeated_bad_credentials(client: AsyncClient) -> None:
    statuses = [(await client.post("/api/agent/v1/metrics", json={})).status_code for _ in range(4)]

    assert statuses == [401, 401, 401, 429]
    locked = await client.post("/api/agent/v1/metrics", json={})
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "rate_limited"
    assert int(locked.headers["Retry-After"]) > 0
