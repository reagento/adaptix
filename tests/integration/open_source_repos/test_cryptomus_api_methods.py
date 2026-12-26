# source: https://github.com/Fsoky/CryptomusAPI
"""Adaptation of the `CryptomusAPI` crypto payment client.

Requests are dataclasses serialized through a module-level shared `Retort`
(`retort.dump(self)` inside `Method.to_json`), responses are parsed back with
per-method `from_json` factories.
"""

import json
from dataclasses import dataclass
from typing import Any, Dict, Generic, List, Optional, TypeVar

import pytest
from tests_helpers import raises_exc

from adaptix import name_mapping
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError

ResponseType = TypeVar("ResponseType")


@dataclass
class CreatePayment:
    amount: str
    currency: str
    lifetime: int
    order_id: Optional[str] = None
    url_return: Optional[str] = None


@pytest.fixture
def retort(default_retort):
    return default_retort.extend(
        recipe=[
            name_mapping(CreatePayment, map={"order_id": "orderId", "url_return": "urlReturn"}),
        ],
    )


@dataclass
class Payment:
    uuid: str
    status: str
    amount: str
    paid: float

    @classmethod
    def from_json(cls, data: Dict[str, Any], retort) -> "Payment":
        return retort.extend(
            recipe=[
                name_mapping(Payment, map={"order_id": "orderId"}),
            ],
        ).load(data, cls)


class Method(Generic[ResponseType]):
    __returning__: type
    __api_method__: str
    __http_method__: str = "POST"

    def __init__(self, retort):
        self._retort = retort

    def to_json(self) -> Optional[Dict[str, Any]]:
        return None

    def build_response(self, json_string: str) -> ResponseType:
        return self.__returning__.from_json(json.loads(json_string), self._retort)  # type: ignore[attr-defined]


class CreatePaymentMethod(Method[Payment]):
    __returning__ = Payment
    __api_method__ = "merchant/payment/create"

    def to_json(self) -> Optional[Dict[str, Any]]:
        request = CreatePayment(amount="10.5", currency="USDT", lifetime=3600)
        return self._retort.dump(request, CreatePayment)


def test_shared_retort_dumps_request_dataclass(retort):
    request = CreatePayment(amount="10.5", currency="USDT", lifetime=3600, order_id="order-1")
    dumped = retort.dump(request, CreatePayment)
    assert dumped == {"amount": "10.5", "currency": "USDT", "lifetime": 3600, "orderId": "order-1", "urlReturn": None}


def test_optional_request_fields_are_dumped_as_none(retort):
    dumped = retort.dump(CreatePayment(amount="1", currency="BTC", lifetime=60), CreatePayment)
    assert dumped["orderId"] is None
    assert dumped["urlReturn"] is None


def test_response_from_json_loads_response_dataclass(default_retort):
    body = json.dumps({"uuid": "abc", "status": "created", "amount": "10.5", "paid": 0})
    assert default_retort.load(json.loads(body), Payment) == Payment(
        uuid="abc",
        status="created",
        amount="10.5",
        paid=0.0,
    )


def test_method_build_response_delegates_to_from_json(default_retort):
    method = CreatePaymentMethod(default_retort)
    assert method.build_response(
        json.dumps({"uuid": "x", "status": "created", "amount": "1", "paid": 0}),
    ) == Payment(uuid="x", status="created", amount="1", paid=0.0)


def test_to_json_uses_dump_with_explicit_type(default_retort):
    dumped = CreatePaymentMethod(default_retort).to_json()
    assert dumped is not None
    assert dumped["currency"] == "USDT"


def test_broken_response_raises_load_error(default_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Payment.__module__}.Payment'>",
            [NoRequiredFieldsLoadError({"amount", "paid", "status"}, {"uuid": "x"})],
        ),
        lambda: default_retort.load({"uuid": "x"}, Payment),
    )


def test_list_of_responses_roundtrip(default_retort):
    payments = [Payment("a", "created", "1", 0), Payment("b", "paid", "2", 2)]
    dumped = default_retort.dump(payments, List[Payment])
    assert default_retort.load(dumped, List[Payment]) == payments
