import typing
from dataclasses import dataclass
from typing import Optional

from tests_helpers import requires

from adaptix._internal.feature_requirement import HAS_SELF_TYPE


@dataclass
class Foo:
    a: int
    next: Optional["Foo"] = None


def test_simple(base_retort):
    dumped_data = {"a": 1, "next": None}
    loaded_data = Foo(a=1)
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, Foo) == loaded_data

    dumped_data = {"a": 1, "next": {"a": 2, "next": None}}
    loaded_data = Foo(a=1, next=Foo(a=2))
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, Foo) == loaded_data

    dumped_data = {"a": 1, "next": {"a": 2, "next": {"a": 3, "next": None}}}
    loaded_data = Foo(a=1, next=Foo(a=2, next=Foo(a=3)))
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, Foo) == loaded_data


@dataclass
class Tree:
    left: Optional["Tree"] = None
    right: Optional["Tree"] = None


def test_several_recursive_types(base_retort):
    dumped_data = {
        "left": {
            "left": {"left": None, "right": None},
            "right": {"left": None, "right": None},
        },
        "right": {"left": None, "right": None},
    }
    loaded_data = Tree(left=Tree(left=Tree(), right=Tree()), right=Tree())
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, Tree) == loaded_data


@requires(HAS_SELF_TYPE)
def test_self_type(base_retort):
    @dataclass
    class WithSelf:
        a: int
        next: Optional[typing.Self] = None

    dumped_data = {"a": 1, "next": None}
    loaded_data = WithSelf(a=1)
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, WithSelf) == loaded_data

    dumped_data = {"a": 1, "next": {"a": 2, "next": None}}
    loaded_data = WithSelf(a=1, next=WithSelf(a=2))
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, WithSelf) == loaded_data

    dumped_data = {"a": 1, "next": {"a": 2, "next": {"a": 3, "next": None}}}
    loaded_data = WithSelf(a=1, next=WithSelf(a=2, next=WithSelf(a=3)))
    assert base_retort.dump(loaded_data) == dumped_data
    assert base_retort.load(dumped_data, WithSelf) == loaded_data
