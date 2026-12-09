from pathlib import Path

import pytest
from pydantic import ValidationError

from sentinel_agent.config import load_config

BASE = {"SENTINEL_AGENT_API_URL": "https://ops.example.com", "SENTINEL_AGENT_TOKEN": "t0ken"}


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "agent.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_yaml_with_defaults(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        """
api_url: https://ops.example.com
token: secret
collection:
  processes: [nginx, postgres]
  services: [nginx, ssh.socket]
""",
    )

    config = load_config(path, env={})

    assert config.interval_seconds == 15
    assert config.metrics_endpoint == "https://ops.example.com/api/agent/v1/metrics"
    assert config.collection.processes == ["nginx", "postgres"]
    # bare names become .service units; explicit unit types are kept
    assert config.collection.services == ["nginx.service", "ssh.socket"]
    assert config.resolve_token() == "secret"


def test_environment_overrides_file(tmp_path: Path) -> None:
    path = write(tmp_path, "api_url: https://a.example.com\ntoken: x\ninterval_seconds: 30\n")

    config = load_config(
        path,
        env={
            "SENTINEL_AGENT_API_URL": "https://b.example.com",
            "SENTINEL_AGENT_INTERVAL_SECONDS": "5",
            "SENTINEL_AGENT_SERVICES": "nginx, cron",
        },
    )

    assert str(config.api_url) == "https://b.example.com/"
    assert config.interval_seconds == 5
    assert config.collection.services == ["nginx.service", "cron.service"]


def test_token_file_is_read_and_stripped(tmp_path: Path) -> None:
    token_file = tmp_path / "token"
    token_file.write_text("abc123\n", encoding="utf-8")

    config = load_config(
        None,
        env={
            "SENTINEL_AGENT_API_URL": "https://x.example.com",
            "SENTINEL_AGENT_TOKEN_FILE": str(token_file),
        },
    )

    assert config.resolve_token() == "abc123"


def test_token_is_not_exposed_in_repr() -> None:
    config = load_config(None, env=BASE)

    assert "t0ken" not in repr(config)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"SENTINEL_AGENT_API_URL": "https://x.example.com"}, "exactly one of 'token'"),
        ({**BASE, "SENTINEL_AGENT_API_URL": "http://x.example.com"}, "must use https"),
        ({**BASE, "SENTINEL_AGENT_INTERVAL_SECONDS": "0"}, "interval_seconds"),
    ],
)
def test_invalid_config_is_rejected(env: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        load_config(None, env=env)


def test_plain_http_allowed_only_when_explicit() -> None:
    config = load_config(
        None,
        env={
            **BASE,
            "SENTINEL_AGENT_API_URL": "http://localhost:8000",
            "SENTINEL_AGENT_ALLOW_INSECURE_HTTP": "true",
        },
    )

    assert config.api_url.scheme == "http"


@pytest.mark.parametrize("unit", ["-H evil", "nginx;reboot", "$(id)", "a b", "../x"])
def test_unsafe_unit_names_are_rejected(unit: str) -> None:
    with pytest.raises(ValidationError, match="invalid systemd unit name"):
        load_config(None, env={**BASE, "SENTINEL_AGENT_SERVICES": unit})


def test_unknown_keys_are_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, "api_url: https://x.example.com\ntoken: x\ninterval: 5\n")

    with pytest.raises(ValidationError, match="interval"):
        load_config(path, env={})


def test_shipped_example_config_is_valid() -> None:
    example = Path(__file__).parents[1] / "deploy" / "agent.example.yaml"

    config = load_config(example, env={})

    assert config.collection.services == ["nginx.service", "ssh.service", "cron.service"]
