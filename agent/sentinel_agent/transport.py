"""HTTP transport to the SentinelOps API, built on the standard library (see ADR-0005).

Failures are classified, because the right reaction differs:
- TransientError  network error, timeout, 5xx, 429  -> keep the data, retry later
- AuthError       401 / 403 / 409                   -> keep the data, retry slowly, log loudly
                                                       (409: this token belongs to another machine)
- EndpointError   404 / 405 / 410                   -> wrong URL or outdated API: same as AuthError
- RejectedError   400 / 413 / 422 / other 4xx       -> the payload will never be accepted: drop it
"""

import json
import ssl
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from sentinel_agent import __version__
from sentinel_agent.schemas import LogBatch, MetricsBatch, SecurityEventBatch


class TransportError(Exception):
    def __init__(
        self, message: str, *, status: int | None = None, retry_after: float | None = None
    ):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class TransientError(TransportError):
    pass


class AuthError(TransportError):
    pass


class EndpointError(TransportError):
    pass


class RejectedError(TransportError):
    pass


class Sender(Protocol):
    def send(self, batch: MetricsBatch) -> None: ...

    def send_logs(self, batch: LogBatch) -> None: ...

    def send_security_events(self, batch: SecurityEventBatch) -> None: ...


def parse_retry_after(value: str | None) -> float | None:
    """Retry-After is either delay-seconds or an HTTP date (RFC 9110)."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max((when - datetime.now(UTC)).total_seconds(), 0.0)


def _error_detail(body: bytes) -> str:
    try:
        error = json.loads(body).get("error", {})
        return f"{error.get('code')}: {error.get('message')}"
    except (ValueError, AttributeError):
        return body[:200].decode("utf-8", errors="replace")


METRICS_PATH = "/api/agent/v1/metrics"
LOGS_PATH = "/api/agent/v1/logs"
SECURITY_PATH = "/api/agent/v1/security-events"


class HttpSender:
    def __init__(
        self,
        api_url: str,
        token: str,
        timeout: float,
        verify_tls: bool = True,
        ca_bundle: Path | None = None,
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._ssl = ssl.create_default_context(cafile=str(ca_bundle) if ca_bundle else None)
        if not verify_tls:
            self._ssl.check_hostname = False
            self._ssl.verify_mode = ssl.CERT_NONE

    def send(self, batch: MetricsBatch) -> None:
        self._post(METRICS_PATH, batch)

    def send_logs(self, batch: LogBatch) -> None:
        self._post(LOGS_PATH, batch)

    def send_security_events(self, batch: SecurityEventBatch) -> None:
        self._post(SECURITY_PATH, batch)

    def _post(self, path: str, payload: BaseModel) -> None:
        request = urllib.request.Request(  # noqa: S310 - scheme validated in config (https/http only)
            self._api_url + path,
            data=payload.model_dump_json().encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": f"sentinelops-agent/{__version__}",
            },
        )
        try:
            with urllib.request.urlopen(  # noqa: S310
                request, timeout=self._timeout, context=self._ssl
            ) as response:
                response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            detail = f"HTTP {status} {_error_detail(exc.read())}"
            retry_after = parse_retry_after(exc.headers.get("Retry-After"))
            if status in (401, 403, 409):
                raise AuthError(detail, status=status) from exc
            if status in (404, 405, 410):
                raise EndpointError(detail, status=status) from exc
            if status == 429 or status >= 500:
                raise TransientError(detail, status=status, retry_after=retry_after) from exc
            raise RejectedError(detail, status=status) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise TransientError(f"connection failed: {reason}") from exc
