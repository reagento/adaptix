# source: https://github.com/matilda408/DoctorShop
# Telegram clinic shop: a large retort with `as_is_*` overrides,
# `ExtraSkip`, custom loaders for enums-as-dict-keys and `ConversionRetort`
# with `coercer`/`link_function` for DB model to DTO conversion.
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import IntEnum
from typing import Any, Dict, List, Optional

import pytest

from adaptix import ExtraSkip, P, as_is_dumper, as_is_loader, dumper, loader, name_mapping
from adaptix.conversion import ConversionRetort, coercer, link_function


class MediaType(IntEnum):
    PHOTO = 1
    VIDEO = 2
    DOCUMENT = 3


class ReferralLevel(IntEnum):
    NONE = 0
    BRONZE = 1
    SILVER = 2
    GOLD = 3


class Role(IntEnum):
    USER = 0
    DOCTOR = 1
    ADMIN = 2


@dataclass
class StorageKey:
    """Storage key that must be dumped to a string as-is"""

    prefix: str
    parts: List[str]

    def __post_init__(self):
        if not self.prefix:
            raise ValueError("empty prefix")


@dataclass
class MenuButtonDto:
    text: str
    url: Optional[str] = None


@dataclass
class MenuSettingsDto:
    buttons: List[MenuButtonDto]
    inline: bool = False


@dataclass
class ReferralSettingsDto:
    # Mapping with enum keys: JSON has only string keys
    levels: Dict[ReferralLevel, int]


@dataclass
class NotificationSettingsDto:
    enabled: bool
    send_at: Optional[datetime] = None


@dataclass
class PriceDetailsDto:
    price: str
    discount_price: Optional[str] = None


@dataclass
class PlanSnapshotDto:
    name: str
    price_details: PriceDetailsDto
    duration_days: int
    avatar: Any = None


@dataclass
class AccessSettingsDto:
    roles: List[Role]
    show_contacts: bool = False


@dataclass
class MessagePayloadDto:
    text: str
    # Keyboard is normally validated by an external library (pydantic `TypeAdapter`
    # in the original project); here any payload is accepted as-is
    reply_markup: Optional[Any] = None
    media_type: Optional[MediaType] = None


# Custom dumper for storage keys located anywhere in the structure.
# The field is typed as `Any`, so the dumper is bound to the exact field location
build_storage_key_dumper = dumper(P[PlanSnapshotDto].avatar, lambda key: f"{key.prefix}:{','.join(key.parts)}")


@pytest.fixture
def retort(default_retort):
    return default_retort.replace(strict_coercion=False).extend(
        recipe=[
            # Unknown fields must never break loading stored messages
            name_mapping(extra_in=ExtraSkip()),
            # `datetime` objects are already parsed by the storage layer,
            # so the default ISO format provider must be replaced with a pass-through
            as_is_loader(datetime),
            as_is_dumper(datetime),
            # JSON object keys are always strings, but the model uses enum keys
            loader(
                dict[ReferralLevel, int],
                lambda data: {ReferralLevel(int(k)): v for k, v in data.items()},
            ),
            # Custom dumper for the storage key field
            build_storage_key_dumper,
        ],
    )


@dataclass
class PaymentGateway:
    """DB model of a payment gateway with encrypted settings blob"""

    id: int
    type: str
    settings: Optional[Dict[str, Any]] = None


@dataclass
class YooKassaGatewaySettingsDto:
    shop_id: str
    secret_key: str
    notification_secret: Optional[str] = None


def convert_settings(payment_gateway: PaymentGateway) -> Any:
    if not payment_gateway.settings:
        return None
    if payment_gateway.type != "yookassa":
        raise ValueError(f"Unknown gateway type: {payment_gateway.type}")
    return YooKassaGatewaySettingsDto(**payment_gateway.settings)


@dataclass
class MessageRow:
    payload: Dict[str, Any]


@dataclass
class PaymentGatewayDto:
    id: int
    type: str
    settings: Optional[YooKassaGatewaySettingsDto] = None


@pytest.fixture
def conversion_retort(retort):
    return ConversionRetort(
        recipe=[
            # Enum roles are stored as integers in JSONB columns
            coercer(int, Role, Role),
            # Raw payloads from the DB are converted by reusing the morphing retort loader
            coercer(MessageRow, MessagePayloadDto, lambda row: retort.load(row.payload, MessagePayloadDto)),
            # Gateway settings are loaded by a dedicated function
            link_function(convert_settings, "settings"),
        ],
    )


def test_load_stored_message_with_unknown_fields(retort):
    assert retort.load(
        {
            "text": "Ваш приём завтра",
            "reply_markup": {"inline_keyboard": [[{"text": "OK"}]]},
            "media_type": 2,
            "future_field": "ignored",
        },
        MessagePayloadDto,
    ) == MessagePayloadDto(
        text="Ваш приём завтра",
        reply_markup={"inline_keyboard": [[{"text": "OK"}]]},
        media_type=MediaType.VIDEO,
    )


def test_as_is_datetime_passes_through(retort):
    moment = datetime(2024, 7, 1, 9, 0, tzinfo=timezone.utc)
    # With `as_is_loader`/`as_is_dumper` datetime objects are kept as-is
    assert retort.load({"enabled": True, "send_at": moment}, NotificationSettingsDto) == (
        NotificationSettingsDto(enabled=True, send_at=moment)
    )
    assert retort.dump(NotificationSettingsDto(enabled=True, send_at=moment)) == {
        "enabled": True,
        "send_at": moment,
    }


def test_load_dict_with_enum_keys(retort):
    settings = retort.load({"levels": {"1": 10, "2": 25}}, ReferralSettingsDto)
    assert settings.levels == {ReferralLevel.BRONZE: 10, ReferralLevel.SILVER: 25}


def test_storage_key_dumper_at_any_depth(retort):
    key = StorageKey(prefix="storage", parts=["avatars", "user-42"])
    plan = PlanSnapshotDto(name="basic", price_details=PriceDetailsDto(price="1"), duration_days=1, avatar=key)
    dumped = retort.dump(plan, PlanSnapshotDto)
    assert dumped["avatar"] == "storage:avatars,user-42"


def test_strict_coercion_off_loads_env_like_values(retort):
    # `strict_coercion=False` allows "true"/"42" strings from env vars and INI files
    assert retort.load(
        {
            "name": "basic",
            "price_details": {"price": "990", "discount_price": "490"},
            "duration_days": 30,
        },
        PlanSnapshotDto,
    ) == PlanSnapshotDto(
        name="basic",
        price_details=PriceDetailsDto(price="990", discount_price="490"),
        duration_days=30,
    )


def test_conversion_retort_builds_dto_from_db_model(conversion_retort):
    convert = conversion_retort.get_converter(PaymentGateway, PaymentGatewayDto)
    dto = convert(
        PaymentGateway(
            id=7,
            type="yookassa",
            settings={"shop_id": "shop-1", "secret_key": "live_key"},
        ),
    )
    assert dto == PaymentGatewayDto(
        id=7,
        type="yookassa",
        settings=YooKassaGatewaySettingsDto(
            shop_id="shop-1",
            secret_key="live_key",  # noqa: S106
        ),
    )


def test_conversion_retort_coerces_enum_roles(conversion_retort):
    @dataclass
    class AccessSettingsRow:
        roles: List[int]
        show_contacts: bool = False

    convert = conversion_retort.get_converter(AccessSettingsRow, AccessSettingsDto)
    # Roles come from JSONB as integers
    assert convert(AccessSettingsRow(roles=[0, 2])) == AccessSettingsDto(roles=[Role.USER, Role.ADMIN])


def test_conversion_retort_uses_morphing_loader_for_nested_dtos(conversion_retort):
    convert = conversion_retort.get_converter(MessageRow, MessagePayloadDto)
    assert convert(MessageRow(payload={"text": "hi", "media_type": 1, "unknown": 1})) == MessagePayloadDto(
        text="hi",
        media_type=MediaType.PHOTO,
    )
