"""The agent's main loop: collect -> buffer -> flush, every `interval_seconds`.

Single-threaded on purpose: one loop, no locks, easy to reason about. Sleeping is
done with `Event.wait`, so SIGTERM (systemctl stop) interrupts the wait immediately.
"""

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from sentinel_agent.backoff import Backoff
from sentinel_agent.buffer import BoundedBuffer
from sentinel_agent.recovery import RecoveryExecutor
from sentinel_agent.schemas import (
    AgentInfo,
    DeliveryStats,
    LogBatch,
    LogEntry,
    MetricsBatch,
    RecoveryResult,
    SecurityEvent,
    SecurityEventBatch,
    Snapshot,
)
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
RECOVERY_PAUSE_SECONDS = 60.0  # after the API refused or failed a claim
MAX_PENDING_RESULTS = 20


class Agent:
    def __init__(
        self,
        *,
        collect: Callable[[], Snapshot],
        sender: Sender,
        agent_info: AgentInfo,
        buffer: BoundedBuffer[Snapshot],
        backoff: Backoff,
        interval_seconds: float,
        max_snapshots_per_request: int,
        collect_logs: Callable[[], list[LogEntry]] | None = None,
        log_buffer: BoundedBuffer[LogEntry] | None = None,
        max_logs_per_request: int = 500,
        collect_security_events: Callable[[], list[SecurityEvent]] | None = None,
        security_buffer: BoundedBuffer[SecurityEvent] | None = None,
        recovery: RecoveryExecutor | None = None,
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
        self._collect_logs = collect_logs
        self.log_buffer = log_buffer
        self._log_chunk = max_logs_per_request
        self._collect_security = collect_security_events
        self.security_buffer = security_buffer
        self._clock = clock
        self.stop_event = stop_event or threading.Event()
        self.retry_at = 0.0
        self._reported_drops = 0
        self._recovery = recovery if recovery is not None and recovery.available else None
        self._recovery_retry_at = 0.0
        # Results the API has not acknowledged yet. Re-sent, never re-run: running an
        # action twice is worse than reporting it late.
        self.pending_results: list[tuple[str, RecoveryResult]] = []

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
        if self._collect_logs is not None and self.log_buffer is not None:
            self.log_buffer.extend(self._collect_logs())
        if self._collect_security is not None and self.security_buffer is not None:
            self.security_buffer.extend(self._collect_security())
        if self.buffer.dropped > self._reported_drops:
            logger.warning(
                "buffer_full_dropped_oldest",
                extra={"dropped_total": self.buffer.dropped, "capacity": self.buffer.max_size},
            )
            self._reported_drops = self.buffer.dropped
        self.flush()
        self.recover()

    def flush(self) -> None:
        """Metrics first (the dashboard's live view depends on them), then logs, then
        security events."""
        if self._clock() < self.retry_at:
            return
        sent_all = self._drain(
            self.buffer,
            self._chunk,
            lambda chunk: self._sender.send(
                MetricsBatch(agent=self._info_with_delivery(), snapshots=chunk)
            ),
            "snapshots",
        )
        if sent_all and self.log_buffer is not None:
            sent_all = self._drain(
                self.log_buffer,
                self._log_chunk,
                lambda chunk: self._sender.send_logs(LogBatch(entries=chunk)),
                "log_entries",
            )
        if sent_all and self.security_buffer is not None:
            self._drain(
                self.security_buffer,
                self._log_chunk,
                lambda chunk: self._sender.send_security_events(SecurityEventBatch(events=chunk)),
                "security_events",
            )

    def _info_with_delivery(self) -> AgentInfo:
        """The agent info plus the current delivery state, sent with every batch."""
        return self._info.model_copy(
            update={
                "delivery": DeliveryStats(
                    buffered_snapshots=len(self.buffer),
                    dropped_snapshots=self.buffer.dropped,
                    buffered_logs=len(self.log_buffer) if self.log_buffer is not None else 0,
                    dropped_logs=self.log_buffer.dropped if self.log_buffer is not None else 0,
                )
            }
        )

    def recover(self) -> None:
        """Report pending results, then take at most one action and run it."""
        if self._recovery is None:
            return
        now = self._clock()
        if now < self.retry_at or now < self._recovery_retry_at:
            return
        try:
            while self.pending_results:
                action_id, result = self.pending_results[0]
                try:
                    self._sender.report_recovery(action_id, result)
                except RejectedError as exc:
                    logger.error(
                        "recovery_result_rejected", extra={"id": action_id, "detail": str(exc)}
                    )
                self.pending_results.pop(0)
            commands = self._sender.claim_recovery()
        except (TransientError, AuthError, EndpointError) as exc:
            self._pause_recovery(exc)
            return
        for command in commands:
            logger.info(
                "recovery_action_received",
                extra={"id": command.id, "action": command.action_type, "target": command.target},
            )
            result = self._recovery.execute(command)
            try:
                self._sender.report_recovery(command.id, result)
            except (TransientError, AuthError, EndpointError) as exc:
                self.pending_results.append((command.id, result))
                del self.pending_results[:-MAX_PENDING_RESULTS]
                self._pause_recovery(exc)
                return
            except RejectedError as exc:
                logger.error(
                    "recovery_result_rejected", extra={"id": command.id, "detail": str(exc)}
                )

    def _pause_recovery(self, exc: Exception) -> None:
        self._recovery_retry_at = self._clock() + RECOVERY_PAUSE_SECONDS
        logger.warning(
            "recovery_paused",
            extra={"error": str(exc), "retry_in_s": RECOVERY_PAUSE_SECONDS},
        )

    def _drain(
        self,
        buffer: BoundedBuffer[Any],
        chunk_size: int,
        send: Callable[[list[Any]], None],
        label: str,
    ) -> bool:
        """Send `buffer` in chunks. False when a retry was scheduled (stop sending)."""
        for _ in range(MAX_REQUESTS_PER_FLUSH):
            if not len(buffer):
                return True
            chunk = buffer.peek(chunk_size)
            try:
                send(chunk)
            except RejectedError as exc:
                logger.error(
                    "batch_rejected_dropping",
                    extra={label: len(chunk), "status": exc.status, "detail": str(exc)},
                )
                buffer.discard(len(chunk))
                continue
            except (TransientError, AuthError, EndpointError) as exc:
                self._schedule_retry(exc)
                return False
            buffer.discard(len(chunk))
            if self._backoff.attempt:
                logger.info("api_reachable_again", extra={"buffered": len(self.buffer)})
            self._backoff.reset()
            self.retry_at = 0.0
        return not len(buffer)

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
