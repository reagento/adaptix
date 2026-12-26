# source: https://github.com/pyrorhythm/kuu
"""Adaptation of `kuu.marshal`: msgspec with adaptix as a fallback dumper.

The `Marshal` class routes unknown objects to `Retort.dump` inside msgspec's
`enc_hook`, so any dataclass can be embedded into msgspec-encoded messages.
Known types can be overridden with explicit encoder/decoder hooks.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import msgspec
import pytest

from adaptix import loader


class Priority(Enum):
    LOW = "low"
    HIGH = "high"


@dataclass
class Task:
    title: str
    done: bool
    priority: Priority
    created_at: datetime


@dataclass
class Point:
    x: float
    y: float


def test_adaptix_fallback_dumps_dataclass_into_msgspec(default_retort):
    def enc_hook(obj: Any) -> Any:
        # adaptix dumps arbitrary dataclass instances without an explicit type
        return default_retort.dump(obj)

    encoder = msgspec.json.Encoder(enc_hook=enc_hook)
    payload = {"point": Point(1.5, -2.5)}
    assert msgspec.json.decode(encoder.encode(payload)) == {"point": {"x": 1.5, "y": -2.5}}


def test_enum_hook_takes_priority_over_adaptix(default_retort):
    enc_table = [(Priority, lambda p: p.value)]

    def enc_hook(obj: Any) -> Any:
        for typ, fn in enc_table:
            if isinstance(obj, typ):
                return fn(obj)
        return default_retort.dump(obj)

    encoder = msgspec.json.Encoder(enc_hook=enc_hook)
    assert msgspec.json.decode(encoder.encode(Priority.HIGH)) == "high"


def test_unregister_removes_custom_hook():
    enc_table: list = [(Priority, lambda p: "custom")]

    def unregister(typ: Any) -> None:
        nonlocal enc_table
        enc_table = [(t, f) for t, f in enc_table if t is not typ]

    unregister(Priority)
    assert enc_table == []


def test_msgpack_encoding_roundtrip(default_retort):
    # `kuu.marshal` routes unknown objects to `Retort.dump` inside msgspec's
    # `enc_hook`, with a datetime loader added to the recipe
    def enc_hook(obj: Any) -> Any:
        if isinstance(obj, Priority):
            return obj.value
        retort = default_retort.extend(recipe=[loader(datetime, lambda value: datetime.fromisoformat(value))])
        return retort.dump(obj, Task)

    encoder = msgspec.msgpack.Encoder(enc_hook=enc_hook)
    decoder = msgspec.msgpack.Decoder()
    payload = {
        "task": Task(
            "write tests",
            done=False,
            priority=Priority.HIGH,
            created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        ),
    }
    raw = encoder.encode(payload)
    decoded = decoder.decode(raw)
    assert decoded["task"]["title"] == "write tests"
    assert decoded["task"]["priority"] == "high"


def test_adaptix_dump_of_unregistered_type_raises_type_error(default_retort):
    def enc_hook(obj: Any) -> Any:
        try:
            return default_retort.dump(obj)
        except Exception as exc:
            raise TypeError(f"no encoder registered for {type(obj).__name__}") from exc

    with pytest.raises(TypeError, match="no encoder registered for set"):
        enc_hook({1, 2, 3})
