"""The agent's main loop: collect -> buffer -> flush, every `interval_seconds`.

Single-threaded on purpose: one loop, no locks, easy to reason about. Sleeping is
done with `Event.wait`, so SIGTERM (systemctl stop) interrupts the wait immediately.
"""

import logging
import threading
import time
from collections.abc import Callable

from sentinel_agent.backoff import Backoff
from sentinel_agent.buffer import SnapshotBuffer
from sentinel_agent.schemas import AgentInfo, MetricsBatch, Snapshot
from sentinel_agent.transport import (
    AuthError,
    EndpointError,
    RejectedError,
    Sender,
    TransientError,
)

logger = logging.getLogger(__name__)

AUTH_RETRY_FLOOR_SECONDS = 60.0
MAX_REQUESTS_PER_FLUSH = 25  # bound the work per tick so collection never stalls


class Agent:
    def __init__(
        self,
        *,
        collect: Callable[[], Snapshot],
        sender: Sender,
        agent_info: AgentInfo,
        buffer: SnapshotBuffer,
        backoff: Backoff,
        interval_seconds: float,
        max_snapshots_per_request: int,
        clock: Callable[[], float] = time.monotonic,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._collect = collect
        self._sender = sender
        self._info = agent_info
        self.buffer = buffer
        self._backoff = backoff
        self._interval = interval_seconds
        self._chunk = max_snapshots_per_request
        self._clock = clock
        self.stop_event = stop_event or threading.Event()
        self.retry_at = 0.0
        self._reported_drops = 0

    def run(self) -> None:
        logger.info("agent_started", extra={"interval_s": self._interval})
        next_tick = self._clock()
        while not self.stop_event.is_set():
            self.tick()
            next_tick += self._interval
            now = self._clock()
            if next_tick < now:
                # We fell behind (slow API, laptop sleep). Skip missed ticks instead of
                # bursting to "catch up".
                next_tick = now
            self.stop_event.wait(next_tick - now)
        logger.info("agent_stopped", extra={"unsent_snapshots": len(self.buffer)})

    def stop(self) -> None:
        self.stop_event.set()

    def tick(self) -> None:
        self.buffer.append(self._collect())
        if self.buffer.dropped > self._reported_drops:
            logger.warning(
                "buffer_full_dropped_oldest",
                extra={"dropped_total": self.buffer.dropped, "capacity": self.buffer.max_size},
            )
            self._reported_drops = self.buffer.dropped
        self.flush()

    def flush(self) -> None:
        if self._clock() < self.retry_at:
            return
        for _ in range(MAX_REQUESTS_PER_FLUSH):
            if not len(self.buffer):
                return
            chunk = self.buffer.peek(self._chunk)
            try:
                self._sender.send(MetricsBatch(agent=self._info, snapshots=chunk))
            except RejectedError as exc:
                logger.error(
                    "batch_rejected_dropping",
                    extra={"snapshots": len(chunk), "status": exc.status, "detail": str(exc)},
                )
                self.buffer.discard(len(chunk))
                continue
            except (TransientError, AuthError, EndpointError) as exc:
                self._schedule_retry(exc)
                return
            self.buffer.discard(len(chunk))
            if self._backoff.attempt:
                logger.info("api_reachable_again", extra={"buffered": len(self.buffer)})
            self._backoff.reset()
            self.retry_at = 0.0

    def _schedule_retry(self, exc: TransientError | AuthError | EndpointError) -> None:
        delay = self._backoff.next_delay()
        if exc.retry_after is not None:
            delay = max(delay, exc.retry_after)
        if isinstance(exc, AuthError | EndpointError):
            # A bad token or URL never fixes itself: wait longer and log as an error.
            delay = max(delay, AUTH_RETRY_FLOOR_SECONDS)
            log = logger.error
        else:
            log = logger.warning
        self.retry_at = self._clock() + delay
        log(
            "send_failed_will_retry",
            extra={
                "error": str(exc),
                "status": exc.status,
                "retry_in_s": round(delay, 1),
                "attempt": self._backoff.attempt,
                "buffered": len(self.buffer),
            },
        )
