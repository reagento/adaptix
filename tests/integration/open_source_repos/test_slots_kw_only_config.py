# source: https://github.com/lubaskin/crudik
"""Adaptation of `crudik`'s application config loader.

The project builds its configuration from dataclasses with
``slots=True, kw_only=True`` — adaptix fills such models from nested TOML-like
sections (db, auth, tracing, server) without any custom recipes.
"""

from dataclasses import dataclass
from typing import Optional

from tests_helpers import raises_exc

from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass(slots=True, kw_only=True)
class DbConfig:
    url: str
    echo: bool = False


@dataclass(slots=True, kw_only=True)
class WebAuthConfig:
    client_id: str
    secret: str
    scopes: Optional[list[str]] = None


@dataclass(slots=True, kw_only=True)
class TracingConfig:
    endpoint: str
    sample_ratio: float = 1.0


@dataclass(slots=True, kw_only=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8000


@dataclass(slots=True, kw_only=True)
class Config:
    """Main application configuration."""

    db: DbConfig
    web_auth: WebAuthConfig
    tracing: TracingConfig
    server: ServerConfig


TOML_LIKE = {
    "db": {"url": "postgresql+asyncpg://crudik:secret@localhost/crudik", "echo": True},
    "web_auth": {"client_id": "abc", "secret": "s3cr3t", "scopes": ["read", "write"]},
    "tracing": {"endpoint": "http://localhost:4317", "sample_ratio": 0.5},
    "server": {"host": "0.0.0.0", "port": 9000},  # noqa: S104 - test fixture
}


def test_full_config_is_loaded(default_retort):
    assert default_retort.load(TOML_LIKE, Config) == Config(
        db=DbConfig(url="postgresql+asyncpg://crudik:secret@localhost/crudik", echo=True),
        web_auth=WebAuthConfig(
            client_id="abc",
            secret="s3cr3t",  # noqa: S106 - test fixture
            scopes=["read", "write"],
        ),
        tracing=TracingConfig(endpoint="http://localhost:4317", sample_ratio=0.5),
        server=ServerConfig(host="0.0.0.0", port=9000),  # noqa: S104 - test fixture
    )


def test_server_defaults_are_applied(default_retort):
    data = {**TOML_LIKE, "server": {}}
    assert default_retort.load(data, Config).server == ServerConfig()


def test_kw_only_construction_roundtrips_through_dump(default_retort):
    config = default_retort.load(TOML_LIKE, Config)
    dumped = default_retort.dump(config, Config)
    assert dumped["server"]["port"] == 9000
    assert dumped["web_auth"]["scopes"] == ["read", "write"]


def test_missing_required_section_raises(default_retort):
    partial = {"db": TOML_LIKE["db"]}
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Config.__module__}.Config'>",
            [NoRequiredFieldsLoadError({"web_auth", "server", "tracing"}, partial)],
        ),
        lambda: default_retort.load(partial, Config),
    )


def test_unknown_section_is_ignored_by_default(default_retort):
    data = {**TOML_LIKE, "extra_service": {"enabled": True}}
    config = default_retort.load(data, Config)
    assert config.db.url  # loads fine, extra key does not break the model
