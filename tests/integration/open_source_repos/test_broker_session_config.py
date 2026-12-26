# source: https://github.com/faststream-community/faststream-monitoring
"""Adaptation of `faststream-monitoring` config: TOML dataclasses with helpers.

The monitoring service reads RabbitMQ connection settings into a dataclass and
exposes a ready ``amqp://`` URL through a property; adaptix is used to build
the config from raw TOML data.
"""

from dataclasses import dataclass
from typing import Any, Dict


@dataclass
class RabbitConfig:
    user: str
    password: str
    port: int = 5672
    host: str = "localhost"

    @property
    def url(self) -> str:
        return f"amqp://{self.user}:{self.password}@{self.host}:{self.port}/"


@dataclass
class TraceConfig:
    otlp_endpoint: str


@dataclass
class Config:
    rabbit: RabbitConfig
    trace: TraceConfig


def read_toml(text: str) -> Dict[str, Any]:
    """A minimal TOML-subset reader: only the flat sections used by the tests."""
    result: Dict[str, Any] = {}
    section = result
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = result.setdefault(line[1:-1], {})
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"')
        if value.lstrip("-").isdigit():
            section[key.strip()] = int(value)
        else:
            section[key.strip()] = value
    return result


CONFIG_TEXT = """
[rabbit]
user = "guest"
password = "guest"
port = 5672
host = "rabbit.local"

[trace]
otlp_endpoint = "http://localhost:4317"
"""


def load_config(default_retort) -> Config:
    data = read_toml(CONFIG_TEXT)
    return default_retort.load(data, Config)


def test_config_is_built_from_toml_like_dict(default_retort):
    assert load_config(default_retort) == Config(
        rabbit=RabbitConfig(
            user="guest",
            password="guest",  # noqa: S106 - test fixture
            port=5672,
            host="rabbit.local",
        ),
        trace=TraceConfig(otlp_endpoint="http://localhost:4317"),
    )


def test_amqp_url_property_is_assembled(default_retort):
    config = load_config(default_retort)
    assert config.rabbit.url == "amqp://guest:guest@rabbit.local:5672/"


def test_defaults_fill_missing_connection_settings(default_retort):
    config = default_retort.load({"rabbit": {"user": "u", "password": "p"}, "trace": {"otlp_endpoint": "x"}}, Config)
    assert config == Config(
        rabbit=RabbitConfig(user="u", password="p"),  # noqa: S106 - test fixture
        trace=TraceConfig(otlp_endpoint="x"),
    )
    assert config.rabbit.url == "amqp://u:p@localhost:5672/"
