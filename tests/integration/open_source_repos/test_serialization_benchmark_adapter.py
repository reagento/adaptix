# source: https://github.com/voidfiles/python-serialization-benchmark
"""Adaptation of the `python-serialization-benchmark` adaptix adapter.

The benchmark compares serialization libraries on the same fixtures. Its
adaptix adapter shows the canonical usage: one shared `Retort`, explicit
types for bulk operations (`list[Parent]`), and single-object dumps.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Sequence

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import Retort
from adaptix.load_error import AggregateLoadError, TypeLoadError


@dataclass
class Child:
    w: int
    x: int
    y: str
    z: int


@dataclass
class Parent:
    foo: str
    count: int
    active: bool
    ratio: float
    sub: Child
    subs: List[Child]


JsonObject = Dict[str, Any]


class AdaptixAdapter:
    def __init__(self, retort: Retort) -> None:
        self._retort = retort

    def dump_one(self, value: object) -> JsonObject:
        return self._retort.dump(value, Parent)  # type: ignore[arg-type]

    def load_one(self, value: JsonObject) -> object:
        return self._retort.load(value, Parent)

    def dump_many(self, values: Sequence[object]) -> List[JsonObject]:
        return self._retort.dump(values, List[Parent])  # type: ignore[arg-type]

    def load_many(self, values: Sequence[JsonObject]) -> List[object]:
        return self._retort.load(values, List[Parent])


def make_child(seed: int) -> Child:
    return Child(w=100 + seed, x=20 + seed, y=f"hello-{seed}", z=10 + seed)


def make_parent(seed: int) -> Parent:
    return Parent(
        foo=f"parent-{seed}",
        count=seed,
        active=seed % 2 == 0,
        ratio=seed + 0.5,
        sub=make_child(seed),
        subs=[make_child(seed * 10 + index) for index in range(3)],
    )


def test_single_object_roundtrip(default_retort):
    adapter = AdaptixAdapter(default_retort)
    parent = make_parent(1)
    assert adapter.load_one(adapter.dump_one(parent)) == parent


def test_many_objects_roundtrip_with_explicit_list_type(default_retort):
    adapter = AdaptixAdapter(default_retort)
    parents = [make_parent(seed) for seed in range(5)]
    dumped = adapter.dump_many(parents)
    assert len(dumped) == 5
    assert adapter.load_many(dumped) == parents


def test_dumping_bare_list_without_type_raises(default_retort):
    # A known pitfall: Retort.dump cannot infer the type of a plain list
    with pytest.raises(ValueError, match="Cannot infer the actual type"):
        default_retort.dump([make_parent(1)])


def test_strict_coercion_rejects_string_int(default_retort):
    broken = {
        "foo": "parent",
        "count": "3",
        "active": True,
        "ratio": 1.5,
        "sub": {"w": 1, "x": 2, "y": "a", "z": 3},
        "subs": [],
    }
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Parent.__module__}.Parent'>",
            [with_trail(TypeLoadError(int, "3"), ["count"])],
        ),
        lambda: default_retort.load(broken, Parent),
    )


def test_non_strict_retort_coerces_string_int(default_retort):
    retort = default_retort.replace(strict_coercion=False)
    broken = {
        "foo": "parent",
        "count": "3",
        "active": True,
        "ratio": 1.5,
        "sub": {"w": 1, "x": 2, "y": "a", "z": 3},
        "subs": [],
    }
    assert retort.load(broken, Parent) == Parent(
        foo="parent",
        count=3,
        active=True,
        ratio=1.5,
        sub=Child(w=1, x=2, y="a", z=3),
        subs=[],
    )
