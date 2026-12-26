# source: https://github.com/pypchuk/wallet_pay
"""Adaptation of the `wallet_pay` client for the Yandex Wallet payment API.

The library models payment webhooks (`Update`) and API responses with plain
dataclasses that use camelCase field names, enums for statuses and currency
codes, and loads the whole webhook body as `list[Update]`.
The API client session builds a shared retort that skips private fields and
renames the reserved `with` field, and every response type assembles itself
through a cascading `from_json` with its own retort.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import P, loader, name_mapping
from adaptix.load_error import AggregateLoadError, BadVariantLoadError


class CurrencyCode(Enum):
    TON = "TON"
    BTC = "BTC"
    USDT = "USDT"
    EUR = "EUR"
    USD = "USD"
    RUB = "RUB"


class OrderStatus(Enum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    PAID = "PAID"
    CANCELLED = "CANCELLED"


class UpdateType(Enum):
    ORDER_FAILED = "ORDER_FAILED"
    ORDER_PAID = "ORDER_PAID"


@dataclass
class MoneyAmount:
    currency: CurrencyCode
    amount: int


@dataclass
class PaymentOption:
    id: str
    title: str


@dataclass
class UpdatePayload:
    id: int
    number: str
    external_id: str
    order_amount: MoneyAmount
    order_completed_date_time: datetime
    status: Optional[OrderStatus] = None
    custom_data: Optional[str] = None
    selected_payment_option: Optional[PaymentOption] = None


@dataclass
class Update:
    event_date_time: datetime
    event_id: int
    type: UpdateType
    payload: UpdatePayload


WEBHOOK_BODY = [
    {
        "eventDateTime": "2024-03-01T10:20:30Z",
        "eventId": 123456,
        "type": "ORDER_PAID",
        "payload": {
            "id": 987654,
            "number": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            "externalId": "order-42",
            "orderAmount": {"currency": "USD", "amount": 1500},
            "orderCompletedDateTime": "2024-03-01T10:19:59Z",
            "status": "PAID",
            "customData": "promo-spring",
            "selectedPaymentOption": {"id": "wallet", "title": "Wallet"},
        },
    },
]


def build_retort(default_retort):
    return default_retort.extend(
        recipe=[
            name_mapping(
                UpdatePayload,
                map={
                    "external_id": "externalId",
                    "order_amount": "orderAmount",
                    "order_completed_date_time": "orderCompletedDateTime",
                    "custom_data": "customData",
                    "selected_payment_option": "selectedPaymentOption",
                },
            ),
            name_mapping(Update, map={"event_date_time": "eventDateTime", "event_id": "eventId"}),
            loader(datetime, lambda value: datetime.fromisoformat(value.replace("Z", "+00:00"))),
        ],
    )


@pytest.fixture
def webhook_retort(default_retort):
    return build_retort(default_retort)


def test_webhook_list_is_loaded(webhook_retort):
    updates = webhook_retort.load(WEBHOOK_BODY, List[Update])
    assert updates == [
        Update(
            event_date_time=datetime(2024, 3, 1, 10, 20, 30, tzinfo=timezone.utc),
            event_id=123456,
            type=UpdateType.ORDER_PAID,
            payload=UpdatePayload(
                id=987654,
                number="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                external_id="order-42",
                order_amount=MoneyAmount(currency=CurrencyCode.USD, amount=1500),
                order_completed_date_time=datetime(2024, 3, 1, 10, 19, 59, tzinfo=timezone.utc),
                status=OrderStatus.PAID,
                custom_data="promo-spring",
                selected_payment_option=PaymentOption(id="wallet", title="Wallet"),
            ),
        ),
    ]


def test_optional_fields_stay_none(webhook_retort):
    body = [
        {
            "eventDateTime": "2024-03-01T10:20:30Z",
            "eventId": 1,
            "type": "ORDER_FAILED",
            "payload": {
                "id": 2,
                "number": "x",
                "externalId": "order-1",
                "orderAmount": {"currency": "RUB", "amount": 100},
                "orderCompletedDateTime": "2024-03-01T10:00:00Z",
            },
        },
    ]
    assert webhook_retort.load(body, List[Update]) == [
        Update(
            event_date_time=datetime(2024, 3, 1, 10, 20, 30, tzinfo=timezone.utc),
            event_id=1,
            type=UpdateType.ORDER_FAILED,
            payload=UpdatePayload(
                id=2,
                number="x",
                external_id="order-1",
                order_amount=MoneyAmount(currency=CurrencyCode.RUB, amount=100),
                order_completed_date_time=datetime(2024, 3, 1, 10, 0, tzinfo=timezone.utc),
            ),
        ),
    ]


def test_datetime_is_parsed_with_timezone(webhook_retort):
    update = webhook_retort.load(WEBHOOK_BODY, List[Update])[0]
    assert update.payload.order_completed_date_time == datetime(2024, 3, 1, 10, 19, 59, tzinfo=timezone.utc)


def test_unknown_enum_member_produces_load_error(webhook_retort):
    body = [
        {
            "eventDateTime": "2024-03-01T10:20:30Z",
            "eventId": 1,
            "type": "SOMETHING_NEW",
            "payload": {
                "id": 2,
                "number": "x",
                "externalId": "order-1",
                "orderAmount": {"currency": "RUB", "amount": 100},
                "orderCompletedDateTime": "2024-03-01T10:00:00Z",
            },
        },
    ]
    raises_exc(
        AggregateLoadError(
            "while loading iterable <class 'list'>",
            [
                with_trail(
                    AggregateLoadError(
                        f"while loading model <class '{Update.__module__}.Update'>",
                        [
                            with_trail(
                                BadVariantLoadError(["ORDER_FAILED", "ORDER_PAID"], "SOMETHING_NEW"),
                                ["type"],
                            ),
                        ],
                    ),
                    [0],
                ),
            ],
        ),
        lambda: webhook_retort.load(body, List[Update]),
    )


def test_request_is_dumped_back_to_json(default_retort):
    @dataclass
    class ConfirmPayment:
        merchant_id: int
        order_number: str
        api_key: str

    retort = default_retort.extend(
        recipe=[
            name_mapping(
                ConfirmPayment,
                map={"merchant_id": "merchantId", "order_number": "orderNumber", "api_key": "apiKey"},
            ),
        ],
    )
    request = ConfirmPayment(merchant_id=123, order_number="abc", api_key="secret")
    dumped = retort.dump(request, ConfirmPayment)
    assert dumped == {"merchantId": 123, "orderNumber": "abc", "apiKey": "secret"}


def test_order_amount_response_with_field_loader(default_retort):
    @dataclass
    class OrderAmount:
        total_amount: int

    @dataclass
    class GetOrderAmount:
        status: str
        message: Optional[str] = None
        data: Optional[OrderAmount] = None

    retort = default_retort.extend(recipe=[loader(P[OrderAmount].total_amount, lambda value: int(value))])
    assert retort.load({"status": "SUCCESS", "data": {"total_amount": 42}}, GetOrderAmount) == GetOrderAmount(
        status="SUCCESS",
        data=OrderAmount(total_amount=42),
    )


def test_shared_client_retort_skips_private_fields_and_renames_with(default_retort):
    # the client session builds one retort for all types:
    # private fields are never dumped, and the reserved `with` field is renamed
    @dataclass
    class TransferRequest:
        merchant_id: int
        _with: Optional[str] = None  # `with` is a reserved word in the API
        _internal_token: Optional[str] = None

    retort = default_retort.extend(
        recipe=[
            name_mapping(skip="__.*"),
            name_mapping(map={"_with": "with"}),
        ],
    )
    request = TransferRequest(merchant_id=123, _with="recipient", _internal_token="secret")  # noqa: S106 - test fixture
    assert retort.dump(request, TransferRequest) == {"merchant_id": 123, "with": "recipient"}


def test_nested_response_is_assembled_through_cascading_from_json(default_retort):
    # every response type has its own retort in `from_json`,
    # the outer response delegates the nested model to the inner one
    @dataclass
    class OrderPreview:
        id: str
        amount: int

        @classmethod
        def from_json(cls, data: Dict[str, Any], retort) -> "OrderPreview":
            return retort.extend(recipe=[loader(P[OrderPreview].id, lambda value: str(value))]).load(data, cls)

    @dataclass
    class GetPreviewResponse:
        success: bool
        result: Optional[OrderPreview] = field(default=None)

        @classmethod
        def from_json(cls, data: Dict[str, Any], retort) -> "GetPreviewResponse":
            return retort.extend(
                recipe=[
                    loader(
                        P[GetPreviewResponse].result,
                        lambda value: OrderPreview.from_json(value, retort) if value else None,
                    ),
                ],
            ).load(data, cls)

    # the nested model's field loader (int id to str) runs through the cascade
    assert GetPreviewResponse.from_json(
        {"success": True, "result": {"id": 123456, "amount": 500}},
        default_retort,
    ) == GetPreviewResponse(
        success=True,
        result=OrderPreview(id="123456", amount=500),
    )
    # a null nested model stays null
    assert GetPreviewResponse.from_json({"success": True, "result": None}, default_retort) == GetPreviewResponse(
        success=True,
    )
