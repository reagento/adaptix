# source: https://github.com/DevNordWind/DigitalShop
# Online shop with FastAPI: the whole application configuration is loaded
# section by section from a YAML file through `Retort(strict_coercion=False)`.
# YAML values may be strings, so coercion is always relaxed.
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import Retort, dumper, loader
from adaptix.load_error import AggregateLoadError, ValueLoadError


@dataclass(frozen=True, slots=True)
class SqlAlchemyConfig:
    echo: bool
    pool_pre_ping: bool
    max_overflow: int
    pool_size: int


@dataclass(frozen=True, slots=True, kw_only=True)
class DatabaseConfig:
    db: str
    host: str
    port: int
    username: str
    password: str
    driver: str = "psycopg"
    sql_alchemy: SqlAlchemyConfig

    @property
    def connection_str(self) -> str:
        return f"{self.driver}://{self.username}:{self.password}@{self.host}:{self.port}/{self.db}"


@dataclass(frozen=True, slots=True)
class BotWebhookConfig:
    base_url: str
    secret: Optional[str] = None
    with_ip_filter: bool = False
    path: str = "/webhooks/bots"

    @property
    def url(self) -> str:
        return self.base_url + self.path


@dataclass(frozen=True, slots=True)
class BotConfig:
    token: str
    super_admins: List[int]
    webhook: Optional[BotWebhookConfig] = None


@dataclass(frozen=True, slots=True)
class PaymentConfig:
    provider: str
    shop_id: str
    secret_key: str


@dataclass(frozen=True, slots=True)
class Configuration:
    bot: BotConfig
    db: DatabaseConfig
    payment: PaymentConfig

    @classmethod
    def from_raw(cls, raw: Dict[str, Any], retort: Retort) -> "Configuration":
        return cls(
            bot=retort.load(raw["bot"], BotConfig),
            db=retort.load(raw["postgres"], DatabaseConfig),
            payment=retort.load(raw["payment"], PaymentConfig),
        )


# The application builds one retort with relaxed coercion and reuses it
# for every configuration section
@pytest.fixture
def app_retort(default_retort):
    return default_retort.replace(strict_coercion=False)


RAW_CONFIG = {
    "bot": {
        "token": "123:abc",
        # YAML often quotes numbers in env-driven configs
        "super_admins": [1, 2, 3],
        "webhook": {
            "base_url": "https://shop.example.com",
            "with_ip_filter": True,
        },
    },
    "postgres": {
        "db": "digital_shop",
        "host": "postgres",
        "port": "5432",
        "username": "app",
        "password": "secret",
        "sql_alchemy": {
            "echo": False,
            "pool_pre_ping": True,
            "max_overflow": "10",
            "pool_size": "5",
        },
    },
    "payment": {
        "provider": "yookassa",
        "shop_id": "shop-1",
        "secret_key": "live_key",
    },
}


def build_configuration(app_retort) -> Configuration:
    return Configuration.from_raw(RAW_CONFIG, app_retort)


def test_configuration_is_loaded_section_by_section(app_retort):
    assert build_configuration(app_retort) == Configuration(
        bot=BotConfig(
            token="123:abc",  # noqa: S106 - test fixture
            super_admins=[1, 2, 3],
            webhook=BotWebhookConfig(base_url="https://shop.example.com", with_ip_filter=True),
        ),
        db=DatabaseConfig(
            db="digital_shop",
            host="postgres",
            port=5432,
            username="app",
            password="secret",  # noqa: S106 - test fixture
            sql_alchemy=SqlAlchemyConfig(
                echo=False,
                pool_pre_ping=True,
                max_overflow=10,
                pool_size=5,
            ),
        ),
        payment=PaymentConfig(
            provider="yookassa",
            shop_id="shop-1",
            secret_key="live_key",  # noqa: S106 - test fixture
        ),
    )


def test_string_values_are_coerced(app_retort):
    config = build_configuration(app_retort)
    # `port` and pool sizes come from YAML as strings
    assert (config.db.port, config.db.sql_alchemy.max_overflow, config.db.sql_alchemy.pool_size) == (
        5432,
        10,
        5,
    )


def test_defaults_are_applied(app_retort):
    config = build_configuration(app_retort)
    # `driver` falls back to the default, and the whole webhook
    # section is built from its defaults plus the payload values
    assert config.db.driver == "psycopg"
    assert config.bot.webhook == BotWebhookConfig(base_url="https://shop.example.com", with_ip_filter=True)
    assert config.payment == PaymentConfig(
        provider="yookassa",
        shop_id="shop-1",
        secret_key="live_key",  # noqa: S106 - test fixture
    )


def test_computed_properties_work_after_loading(app_retort):
    config = build_configuration(app_retort)
    assert config.db.connection_str == "psycopg://app:secret@postgres:5432/digital_shop"
    assert config.bot.webhook is not None
    assert config.bot.webhook.url == "https://shop.example.com/webhooks/bots"


def test_invalid_section_raises(app_retort):
    broken = dict(RAW_CONFIG, postgres=dict(RAW_CONFIG["postgres"], port="nope"))
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{DatabaseConfig.__module__}.DatabaseConfig'>",
            [with_trail(ValueLoadError("Bad string format", "nope"), ["port"])],
        ),
        lambda: Configuration.from_raw(broken, app_retort),
    )


# The same application also registers framework-level recipes (from
# `app/infra/framework/adaptix.py`): aiogram media types are serialized
# into plain dicts, and `CurrencyPair` is transferred as "USD:RUB" strings.
# aiogram `MediaId`/`MediaAttachment` are replaced with local lookalikes,
# the shape of the recipe is kept identical to the original.
# `str, Enum` instead of `StrEnum`: the production code targets 3.11+,
# but the tests must run on every supported Python version (StrEnum
# appeared only in 3.11), and adaptix loads string-backed enums identically
class Currency(str, Enum):
    USD = "USD"
    RUB = "RUB"
    UAH = "UAH"


@dataclass(frozen=True, slots=True)
class MediaId:
    file_id: str
    file_unique_id: Optional[str]


@dataclass(frozen=True, slots=True)
class MediaAttachment:
    type: str  # ContentType
    url: Optional[str] = None
    path: Optional[str] = None
    file_id: Optional[MediaId] = None
    use_pipe: bool = False
    kwargs: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CurrencyPair:
    source: Currency
    target: Currency


def deserialize_pair(pair: str) -> CurrencyPair:
    split = pair.split(":")
    return CurrencyPair(source=Currency(split[0]), target=Currency(split[1]))


def _serialize_media_id(media_id: Optional[MediaId]) -> Optional[Dict[str, Any]]:
    if media_id is None:
        return None
    return {"file_id": media_id.file_id, "file_unique_id": media_id.file_unique_id}


def _deserialize_media_id(data: Optional[Dict[str, Any]]) -> Optional[MediaId]:
    if data is None:
        return None
    return MediaId(data["file_id"], data["file_unique_id"])


@pytest.fixture
def framework_retort(default_retort):
    return default_retort.extend(
        recipe=[
            dumper(MediaId, _serialize_media_id),
            loader(MediaId, _deserialize_media_id),
            # The nested dumper must be called explicitly: adaptix does not
            # re-dump already-morphed members of a manually built dict
            dumper(
                MediaAttachment,
                lambda m: {
                    "type": m.type,
                    "url": m.url,
                    "path": m.path,
                    "file_id": _serialize_media_id(m.file_id),
                    "use_pipe": m.use_pipe,
                    "kwargs": m.kwargs,
                },
            ),
            dumper(CurrencyPair, lambda pair: f"{pair.source.value}:{pair.target.value}"),
            loader(CurrencyPair, deserialize_pair),
        ],
    )


def test_media_attachment_is_dumped_into_plain_dict(framework_retort):
    dumped = framework_retort.dump(
        MediaAttachment(type="photo", url="https://example.com/1.jpg", file_id=MediaId("file-id", "unique-id")),
        MediaAttachment,
    )
    assert dumped == {
        "type": "photo",
        "url": "https://example.com/1.jpg",
        "path": None,
        "file_id": {"file_id": "file-id", "file_unique_id": "unique-id"},
        "use_pipe": False,
        "kwargs": {},
    }
    # `None` media id passes through the None-safe dumper
    assert framework_retort.dump(None, Optional[MediaId]) is None
    assert framework_retort.load({"file_id": "file-id", "file_unique_id": "unique-id"}, MediaId) == MediaId(
        "file-id",
        "unique-id",
    )


def test_currency_pair_roundtrip_through_string(framework_retort):
    pair = CurrencyPair(source=Currency.USD, target=Currency.RUB)
    assert framework_retort.dump(pair, CurrencyPair) == "USD:RUB"
    assert framework_retort.load("USD:UAH", CurrencyPair) == CurrencyPair(source=Currency.USD, target=Currency.UAH)
