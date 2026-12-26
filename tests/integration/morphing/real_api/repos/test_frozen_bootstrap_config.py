# source: https://github.com/lubaskin/dreamteams
"""Adaptation of `dreamteams`' bootstrap configuration.

Like `crudik`, the project reads its TOML config through a shared `Retort`,
but the models here are even stricter: ``slots=True, frozen=True, kw_only=True``.
The db section carries per-process connection pool caps used to size the
pgbouncer pool across API workers.
"""

from dataclasses import dataclass
from typing import Dict, Optional

import pytest
from tests_helpers import raises_exc

from adaptix import Retort
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass(slots=True, frozen=True, kw_only=True)
class DbConfig:
    user: str
    password: str
    host: str
    port: int
    db_name: str
    # Collective per-process caps shared across all API workers.
    max_total_pool_size: int
    max_total_overflow: int

    def per_worker_pool_size(self, workers: int) -> int:
        return self.max_total_pool_size // workers


@dataclass(slots=True, frozen=True, kw_only=True)
class CorsConfig:
    origins: list[str]
    allow_credentials: bool = False


@dataclass(slots=True, frozen=True, kw_only=True)
class ServerConfig:
    host: str
    port: int
    root_path: str = ""


@dataclass(slots=True, frozen=True, kw_only=True)
class SuperuserConfig:
    login: str
    password: str
    email: Optional[str] = None


@dataclass(slots=True, frozen=True, kw_only=True)
class Config:
    db: DbConfig
    cors: CorsConfig
    server: ServerConfig
    superuser: SuperuserConfig


TOML_LIKE: Dict = {
    "db": {
        "user": "dreamteams",
        "password": "dream-pass",
        "host": "pg.internal",
        "port": 5432,
        "db_name": "dreamteams",
        "max_total_pool_size": 40,
        "max_total_overflow": 20,
    },
    "cors": {"origins": ["https://dreamteams.example"], "allow_credentials": True},
    "server": {"host": "0.0.0.0", "port": 8000},  # noqa: S104 - test fixture
    "superuser": {"login": "root", "password": "root-pass", "email": "root@example.com"},
}


def test_full_config_is_loaded():
    assert Retort().load(TOML_LIKE, Config) == Config(
        db=DbConfig(
            user="dreamteams",
            password="dream-pass",  # noqa: S106 - test fixture
            host="pg.internal",
            port=5432,
            db_name="dreamteams",
            max_total_pool_size=40,
            max_total_overflow=20,
        ),
        cors=CorsConfig(origins=["https://dreamteams.example"], allow_credentials=True),
        server=ServerConfig(host="0.0.0.0", port=8000),  # noqa: S104 - test fixture
        superuser=SuperuserConfig(
            login="root",
            password="root-pass",  # noqa: S106 - test fixture
            email="root@example.com",
        ),
    )


def test_frozen_models_stay_frozen_after_load():
    config = Retort().load(TOML_LIKE, Config)
    with pytest.raises(AttributeError):
        config.db.port = 1234  # type: ignore[misc]


def test_pool_cap_helper_divides_across_workers():
    config = Retort().load(TOML_LIKE, Config)
    assert config.db.per_worker_pool_size(4) == 10


def test_missing_section_raises():
    broken = {k: v for k, v in TOML_LIKE.items() if k != "superuser"}
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Config.__module__}.Config'>",
            [NoRequiredFieldsLoadError({"superuser"}, broken)],
        ),
        lambda: Retort().load(broken, Config),
    )


def test_dump_reconstructs_identical_payload():
    config = Retort().load(TOML_LIKE, Config)
    expected = {**TOML_LIKE, "server": {**TOML_LIKE["server"], "root_path": ""}}
    assert Retort().dump(config, Config) == expected
