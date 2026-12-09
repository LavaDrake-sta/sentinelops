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
from sentinel_agent.buffer import SnapshotBuffer
from sentinel_agent.config import AgentConfig, CollectionConfig, load_config
from sentinel_agent.logging_setup import configure_logging
from sentinel_agent.schemas import MetricsBatch
from sentinel_agent.snapshot import SnapshotCollector, build_agent_info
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
    agent = Agent(
        collect=SnapshotCollector(config.collection).collect,
        sender=HttpSender(
            config.metrics_endpoint,
            config.resolve_token(),
            timeout=config.request_timeout_seconds,
            verify_tls=config.verify_tls,
            ca_bundle=config.ca_bundle,
        ),
        agent_info=build_agent_info(),
        buffer=SnapshotBuffer(config.buffer_max_snapshots),
        backoff=Backoff(config.backoff_base_seconds, config.backoff_max_seconds),
        interval_seconds=config.interval_seconds,
        max_snapshots_per_request=config.max_snapshots_per_request,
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
            "endpoint": config.metrics_endpoint,
            "processes": config.collection.processes,
            "services": config.collection.services,
        },
    )
    agent.run()
    return 0


def main(argv: list[str] | None = None) -> int:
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
