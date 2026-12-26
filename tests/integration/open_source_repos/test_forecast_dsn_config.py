# source: https://github.com/yarqr/weather-forecast
"""Adaptation of the `weather-forecast` backend config.

Connection settings are plain dataclasses with a ``make_dsn`` helper built on
top of SQLAlchemy's ``URL.create``; the Redis part has several optional fields
that adaptix leaves as ``None`` when the config omits them.
"""

from typing import Optional

from sqlalchemy import URL
from tests_helpers import raises_exc, with_trail

from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError, TypeLoadError


class DatabaseConfigPart:
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        database: str,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.database = database

    def make_dsn(self) -> str:
        return URL.create(
            "postgresql+asyncpg",
            self.username,
            self.password,
            self.host,
            self.port,
            self.database,
        ).render_as_string(hide_password=False)


class RedisConfigPart:
    def __init__(
        self,
        host: str,
        port: int,
        username: Optional[str] = None,
        password: Optional[str] = None,
        database: int = 0,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.database = database

    def make_dsn(self) -> str:
        return URL.create(
            "redis",
            self.username,
            self.password,
            self.host,
            self.port,
            str(self.database),
        ).render_as_string(hide_password=False)


DB_SECTION = {
    "host": "db.internal",
    "port": 5432,
    "username": "weather",
    "password": "weather-pass",
    "database": "forecast",
}
REDIS_SECTION = {
    "host": "cache.internal",
    "port": 6379,
}


def test_database_part_is_loaded_and_renders_dsn(default_retort):
    part = default_retort.replace(strict_coercion=False).load(DB_SECTION, DatabaseConfigPart)
    assert part.make_dsn() == "postgresql+asyncpg://weather:weather-pass@db.internal:5432/forecast"


def test_redis_optional_fields_stay_none(default_retort):
    # `RedisConfigPart` has no `__eq__`, so `make_dsn` (which renders every
    # field, including `None` username/password and the default database)
    # is the single check that covers all the optional values at once
    assert default_retort.load(REDIS_SECTION, RedisConfigPart).make_dsn() == "redis://cache.internal:6379/0"


def test_redis_with_credentials_renders_full_dsn(default_retort):
    section = {**REDIS_SECTION, "username": "cache", "password": "pw", "database": 3}
    part = default_retort.load(section, RedisConfigPart)
    assert part.make_dsn() == "redis://cache:pw@cache.internal:6379/3"


def test_missing_required_host_raises(default_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{DatabaseConfigPart.__module__}.DatabaseConfigPart'>",
            [NoRequiredFieldsLoadError({"host"}, {"port": 5432, "username": "u", "password": "p", "database": "d"})],
        ),
        lambda: default_retort.load(
            {"port": 5432, "username": "u", "password": "p", "database": "d"},
            DatabaseConfigPart,
        ),
    )


def test_wrong_port_type_raises(default_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{DatabaseConfigPart.__module__}.DatabaseConfigPart'>",
            [with_trail(TypeLoadError(int, "not-a-number"), ["port"])],
        ),
        lambda: default_retort.load({**DB_SECTION, "port": "not-a-number"}, DatabaseConfigPart),
    )
