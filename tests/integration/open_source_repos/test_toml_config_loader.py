# source: https://github.com/SamWarden/user_service
# Clean architecture user service: the whole TOML configuration is loaded
# through a plain `Retort`, with optional sections selected by scope.
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from tests_helpers import raises_exc

from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass(frozen=True)
class DatabaseConfig:
    dsn: str
    echo: bool = False


@dataclass(frozen=True)
class RedisConfig:
    url: str
    db_index: int = 0


@dataclass(frozen=True)
class JwtConfig:
    secret_key: str
    access_token_ttl: int = 900


@dataclass(frozen=True)
class AppConfig:
    database: DatabaseConfig
    redis: RedisConfig
    jwt: JwtConfig
    superusers: List[str] = field(default_factory=list)


TOML_TEXT = """
superusers = ["admin", "root"]

[database]
dsn = "postgresql://user:pass@localhost:5432/users"
echo = true

[redis]
url = "redis://localhost:6379"
db_index = 2

[jwt]
secret_key = "super-secret"
access_token_ttl = 1800
"""


def _parse_scalar(value: str) -> Any:
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1]
    if value == "true":
        return True
    if value == "false":
        return False
    return int(value)


def read_toml(text: str) -> Dict[str, Any]:
    """A minimal TOML subset parser: sections, scalars and string lists"""
    result: Dict[str, Any] = {}
    current = result
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = result.setdefault(line[1:-1], {})
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if value.startswith("["):
            items = re.findall(r'"([^"]*)"', value)
            current[key.strip()] = items
        else:
            current[key.strip()] = _parse_scalar(value)
    return result


def load_config(default_retort, config_type, data: Dict[str, Any], config_scope: Optional[str] = None):
    if config_scope is not None:
        data = data[config_scope]
    return default_retort.load(data, config_type)


def test_load_full_toml_config(default_retort):
    assert load_config(default_retort, AppConfig, read_toml(TOML_TEXT)) == AppConfig(
        database=DatabaseConfig(dsn="postgresql://user:pass@localhost:5432/users", echo=True),
        redis=RedisConfig(url="redis://localhost:6379", db_index=2),
        jwt=JwtConfig(secret_key="super-secret", access_token_ttl=1800),  # noqa: S106 - test fixture
        superusers=["admin", "root"],
    )


def test_defaults_are_applied(default_retort):
    assert load_config(
        default_retort,
        AppConfig,
        {
            "database": {"dsn": "sqlite:///db"},
            "redis": {"url": "redis://localhost"},
            "jwt": {"secret_key": "k"},
        },
    ) == AppConfig(
        database=DatabaseConfig(dsn="sqlite:///db"),
        redis=RedisConfig(url="redis://localhost"),
        jwt=JwtConfig(secret_key="k"),  # noqa: S106 - test fixture
    )


def test_load_single_section_by_scope(default_retort):
    data = read_toml(TOML_TEXT)
    assert load_config(default_retort, JwtConfig, data, config_scope="jwt") == JwtConfig(
        secret_key="super-secret",  # noqa: S106 - test fixture
        access_token_ttl=1800,
    )


def test_missing_required_field_raises(default_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{JwtConfig.__module__}.JwtConfig'>",
            [NoRequiredFieldsLoadError({"secret_key"}, {})],
        ),
        lambda: load_config(default_retort, JwtConfig, {}),
    )
