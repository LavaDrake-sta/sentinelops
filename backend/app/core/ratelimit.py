"""In-process rate limiting for the public agent endpoints.

Token buckets per key (client IP or agent id), kept in process memory. That is enough
for one API process; several replicas would share the counters in Redis instead (the
interface stays the same). The number of tracked keys is bounded, so a flood of
distinct IPs cannot grow memory without limit - the least recently seen key is dropped.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated: float


class KeyedBuckets:
    """`capacity` requests at once, refilled at `capacity` per `period_seconds`."""

    def __init__(
        self,
        capacity: int,
        period_seconds: float,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.capacity = float(capacity)
        self.refill_per_second = capacity / period_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def _bucket(self, key: str) -> _Bucket:
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = _Bucket(self.capacity, now)
            self._buckets[key] = bucket
            if len(self._buckets) > self.max_keys:
                self._buckets.popitem(last=False)
        else:
            elapsed = now - bucket.updated
            bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.refill_per_second)
            bucket.updated = now
            self._buckets.move_to_end(key)
        return bucket

    def _wait(self, bucket: _Bucket) -> int:
        return max(1, math.ceil((1 - bucket.tokens) / self.refill_per_second))

    def take(self, key: str) -> int:
        """Spend one token. Returns 0 when allowed, else the seconds to wait."""
        bucket = self._bucket(key)
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return 0
        return self._wait(bucket)

    def blocked_for(self, key: str) -> int:
        """Seconds until a token is available, without spending one."""
        bucket = self._bucket(key)
        return 0 if bucket.tokens >= 1 else self._wait(bucket)


class AgentLimits:
    """The two limits on /api/agent/*.

    - Failed authentication per client IP: `auth_failures` tries, then roughly one more
      per window slice. Guessing a 256-bit token is hopeless anyway; this keeps the
      database from being hammered by the attempts.
    - Requests per authenticated agent: a normal agent sends ~8 per minute, so the
      default budget is generous for bursts (a backlog after an outage) yet stops a
      leaked token from flooding ingestion.
    """

    def __init__(
        self,
        *,
        agent_requests_per_minute: int,
        auth_failures: int,
        auth_failure_window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_agent = KeyedBuckets(agent_requests_per_minute, 60, clock=clock)
        self.auth_failures = KeyedBuckets(auth_failures, auth_failure_window_seconds, clock=clock)
