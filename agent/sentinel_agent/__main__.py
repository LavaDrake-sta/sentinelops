"""Command line entry point.

sentinel-agent --config /etc/sentinelops/agent.yaml     # run as a service
sentinel-agent --once                                     # print one batch as JSON, send nothing
"""

import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path
from types import FrameType

from sentinel_agent import __version__
from sentinel_agent.agent import Agent
from sentinel_agent.backoff import Backoff
from sentinel_agent.buffer import BoundedBuffer, SnapshotBuffer
from sentinel_agent.config import AgentConfig, CollectionConfig, load_config
from sentinel_agent.enroll import main as enroll_main
from sentinel_agent.logging_setup import configure_logging
from sentinel_agent.logs.agent_handler import AgentLogHandler
from sentinel_agent.logs.collector import LogCollector
from sentinel_agent.recovery import RecoveryExecutor
from sentinel_agent.runtime import (
    AlreadyRunningError,
    InstanceLock,
    StateStore,
    default_runtime_dir,
    default_state_dir,
)
from sentinel_agent.schemas import MetricsBatch
from sentinel_agent.security.auth import AuthEventCollector
from sentinel_agent.snapshot import SnapshotCollector, build_agent_info, build_scope
from sentinel_agent.transport import HttpSender

DEFAULT_CONFIG = Path("/etc/sentinelops/agent.yaml")
logger = logging.getLogger("sentinel_agent")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="sentinel-agent", description=__doc__)
    parser.add_argument("--config", type=Path, help=f"YAML config (default: {DEFAULT_CONFIG})")
    parser.add_argument(
        "--once", action="store_true", help="collect one snapshot, print it as JSON and exit"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def _config_path(args: argparse.Namespace) -> Path | None:
    if args.config:
        return Path(args.config)
    env_path = os.environ.get("SENTINEL_AGENT_CONFIG")
    if env_path:
        return Path(env_path)
    return DEFAULT_CONFIG if DEFAULT_CONFIG.exists() else None


def run_once(collection: CollectionConfig) -> int:
    """Dry run: no API needed. Waits 1 s so CPU and network rates are meaningful."""
    collector = SnapshotCollector(collection)
    time.sleep(1)
    batch = MetricsBatch(agent=build_agent_info(), snapshots=[collector.collect()])
    # Write UTF-8 bytes: print() would use the console code page on Windows (e.g. cp1255),
    # which produces invalid JSON once a name contains non-ASCII text.
    sys.stdout.buffer.write(batch.model_dump_json(indent=2).encode("utf-8") + b"\n")
    sys.stdout.flush()
    return 0


def run_service(config: AgentConfig) -> int:
    lock = InstanceLock(config.lock_file or default_runtime_dir() / "sentinel-agent.lock")
    try:
        lock.acquire()
    except AlreadyRunningError as exc:
        logger.error("already_running", extra={"reason": str(exc)})
        return 3
    state = StateStore((config.state_dir or default_state_dir()) / "state.json")

    agent_handler: AgentLogHandler | None = None
    if config.logs.agent:
        agent_handler = AgentLogHandler()
        logging.getLogger().addHandler(agent_handler)
    logs = LogCollector(
        state=state,
        journald=config.logs.journald,
        files=config.logs.files,
        agent_handler=agent_handler,
    )

    auth_events = (
        AuthEventCollector(state)
        if config.security.enabled and config.security.auth_events
        else None
    )

    recovery = RecoveryExecutor(config.recovery, config.collection.services)
    info = build_agent_info(recovery=recovery.offers(), scope=build_scope(config))
    if info.machine_id is None:
        logger.warning("machine_id_unavailable")
    agent = Agent(
        collect=SnapshotCollector(config.collection, security=config.security).collect,
        sender=HttpSender(
            str(config.api_url),
            config.resolve_token(),
            timeout=config.request_timeout_seconds,
            verify_tls=config.verify_tls,
            ca_bundle=config.ca_bundle,
        ),
        agent_info=info,
        buffer=SnapshotBuffer(config.buffer_max_snapshots),
        backoff=Backoff(config.backoff_base_seconds, config.backoff_max_seconds),
        interval_seconds=config.interval_seconds,
        max_snapshots_per_request=config.max_snapshots_per_request,
        collect_logs=logs.collect,
        log_buffer=BoundedBuffer(config.logs.buffer_max_entries),
        max_logs_per_request=config.logs.max_entries_per_request,
        collect_security_events=auth_events.collect if auth_events else None,
        security_buffer=BoundedBuffer(config.security.buffer_max_events) if auth_events else None,
        recovery=recovery,
    )

    def _handle_signal(signum: int, _frame: FrameType | None) -> None:
        logger.info("shutdown_requested", extra={"signal": signal.Signals(signum).name})
        agent.stop()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    if not config.verify_tls:
        logger.warning("tls_verification_disabled")
    logger.info(
        "config_loaded",
        extra={
            "api_url": str(config.api_url),
            "processes": config.collection.processes,
            "services": config.collection.services,
            "log_files": [str(f) for f in config.logs.files],
            "recovery_restart_services": config.recovery.restart_services
            if recovery.available
            else [],
            "machine_id": info.machine_id,
        },
    )
    try:
        agent.run()
    finally:
        lock.release()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "enroll":
        return enroll_main(argv[1:])
    args = _parse_args(argv)
    path = _config_path(args)
    try:
        if args.once:
            configure_logging("WARNING", stream=sys.stderr)  # stdout is the JSON
            collection = load_config(path).collection if path else CollectionConfig()
            return run_once(collection)
        if path is None and "SENTINEL_AGENT_API_URL" not in os.environ:
            print(
                f"error: no config file ({DEFAULT_CONFIG} not found) and no env vars",
                file=sys.stderr,
            )
            return 2
        config = load_config(path)
        configure_logging(config.log_level)
        return run_service(config)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
