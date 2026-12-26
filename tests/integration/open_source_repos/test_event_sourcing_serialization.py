# source: https://github.com/waku-py/waku
# Event sourcing framework: events are stored in their original form
# and serialized with adaptix `Retort`. Custom serializers extend the
# default retort via `.extend(recipe=[...])`.
# https://waku-py.github.io/features/eventsourcing/schema-evolution/
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Dict
from uuid import UUID

import pytest

from adaptix import Retort, dumper, loader


class StreamId:
    """Aggregate stream identifier stored as a string in the event store"""

    __slots__ = ("value",)

    def __init__(self, value: str):
        self.value = value

    @classmethod
    def from_value(cls, value: str) -> "StreamId":
        return cls(value)

    def __eq__(self, other):
        return isinstance(other, StreamId) and self.value == other.value

    def __hash__(self):
        return hash(self.value)

    def __repr__(self):
        return f"StreamId({self.value!r})"


# `dumper(StreamId, str)` dumps `str(StreamId)`, which falls back to the class
# `__repr__` — the store would receive `"StreamId('abc')"` instead of the raw
# `"abc"`, so a dedicated dumper producing the raw value is required
class MoneyDepositedType(Enum):
    CASH = "cash"
    CARD = "card"


@pytest.fixture
def default_retort(base_retort):
    # Base retort used by `JsonEventSerializer`: built-in support for
    # `datetime`, `UUID`, `Decimal` and `Enum` plus custom `StreamId` handling
    return base_retort.extend(
        recipe=[
            loader(UUID, UUID),
            dumper(UUID, str),
            loader(StreamId, StreamId.from_value),
            dumper(StreamId, lambda stream_id: stream_id.value),
        ],
    )


@dataclass(frozen=True)
class AccountOpened:
    account_id: UUID
    stream_id: StreamId
    owner: str
    opened_at: datetime


@dataclass(frozen=True)
class MoneyDeposited:
    account_id: UUID
    stream_id: StreamId
    amount: Decimal
    deposit_type: MoneyDepositedType
    deposited_at: datetime


# A serializer variant that stores `datetime` as UNIX timestamps
# for cross-language interop. It is built by extending the default retort.
def build_unix_timestamp_retort(default_retort):
    return default_retort.extend(
        recipe=[
            loader(datetime, lambda v: datetime.fromtimestamp(v, tz=timezone.utc)),
            dumper(datetime, lambda v: int(v.timestamp())),
        ],
    )


def serialize_event(event, serializer_retort: Retort) -> Dict[str, Any]:
    return serializer_retort.dump(event, type(event))


def deserialize_event(data: Dict[str, Any], event_type, serializer_retort: Retort):
    return serializer_retort.load(data, event_type)


ACCOUNT_OPENED = AccountOpened(
    account_id=UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8"),
    stream_id=StreamId.from_value("account-42"),
    owner="Alice",
    opened_at=datetime(2024, 6, 1, 10, 0, tzinfo=timezone.utc),
)

MONEY_DEPOSITED = MoneyDeposited(
    account_id=UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8"),
    stream_id=StreamId.from_value("account-42"),
    amount=Decimal("150.50"),
    deposit_type=MoneyDepositedType.CARD,
    deposited_at=datetime(2024, 6, 2, 12, 30, tzinfo=timezone.utc),
)


def test_default_retort_serializes_events(default_retort):
    assert serialize_event(ACCOUNT_OPENED, default_retort) == {
        "account_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
        "stream_id": "account-42",
        "owner": "Alice",
        "opened_at": "2024-06-01T10:00:00+00:00",
    }
    assert serialize_event(MONEY_DEPOSITED, default_retort) == {
        "account_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
        "stream_id": "account-42",
        "amount": "150.50",
        "deposit_type": "card",
        "deposited_at": "2024-06-02T12:30:00+00:00",
    }


def test_default_retort_roundtrip(default_retort):
    for event in (ACCOUNT_OPENED, MONEY_DEPOSITED):
        data = serialize_event(event, default_retort)
        assert deserialize_event(data, type(event), default_retort) == event


@pytest.fixture
def unix_timestamp_retort(default_retort):
    return build_unix_timestamp_retort(default_retort)


def test_extended_retort_uses_unix_timestamps(unix_timestamp_retort):
    # `.extend()` overrides only `datetime` handling,
    # the rest of the types keep the default representation
    assert serialize_event(MONEY_DEPOSITED, unix_timestamp_retort) == {
        "account_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
        "stream_id": "account-42",
        "amount": "150.50",
        "deposit_type": "card",
        "deposited_at": 1717331400,
    }
    assert (
        deserialize_event(
            serialize_event(MONEY_DEPOSITED, unix_timestamp_retort),
            MoneyDeposited,
            unix_timestamp_retort,
        )
        == MONEY_DEPOSITED
    )


def test_extended_retort_does_not_affect_default_one(default_retort):
    # The default retort must still serialize datetime as ISO strings
    dumped = serialize_event(MONEY_DEPOSITED, default_retort)
    assert dumped["deposited_at"] == "2024-06-02T12:30:00+00:00"
