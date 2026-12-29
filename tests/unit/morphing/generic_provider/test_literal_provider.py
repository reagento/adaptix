# ruff: noqa: FBT003
from enum import Enum
from typing import Any, Iterable, Literal
from uuid import uuid4

import pytest
from tests_helpers import raises_exc

from adaptix import P, Provider, dumper, loader
from adaptix._internal.morphing.load_error import BadVariantLoadError


def test_loader_base(base_retort):
    loader = base_retort.get_loader(
        Literal["a", "b", 10],
    )

    assert loader("a") == "a"
    assert loader("b") == "b"
    assert loader(10) == 10

    raises_exc(
        BadVariantLoadError({"a", "b", 10}, "c"),
        lambda: loader("c"),
    )


def _is_exact_zero(arg):
    return type(arg) is int and arg == 0


def _is_exact_one(arg):
    return type(arg) is int and arg == 1


def test_coercion(base_retort, strict_coercion):
    # Literal definition could have very strange behavior
    # due to type cache and 0 == False, 1 == True,
    # so Literal[0, 1] sometimes returns Literal[False, True]
    # and vice versa.
    # We add a random string at the end to suppress caching

    rnd_val1 = uuid4().hex
    literal_loader = base_retort.get_loader(
        Literal[0, 1, rnd_val1],
    )

    assert _is_exact_zero(literal_loader(0))
    assert _is_exact_one(literal_loader(1))

    # Lax coercion accepts 0/1 for False/True, strict one does not.
    if strict_coercion:
        raises_exc(
            BadVariantLoadError({0, 1, rnd_val1}, False),
            lambda: literal_loader(False),
        )
        raises_exc(
            BadVariantLoadError({0, 1, rnd_val1}, True),
            lambda: literal_loader(True),
        )
    else:
        assert literal_loader(False) is False
        assert literal_loader(True) is True

    rnd_val2 = uuid4().hex
    bool_loader = base_retort.get_loader(
        Literal[False, True, rnd_val2],
    )

    assert bool_loader(False) is False
    assert bool_loader(True) is True

    if strict_coercion:
        raises_exc(
            BadVariantLoadError({False, True, rnd_val2}, 0),
            lambda: bool_loader(0),
        )
        raises_exc(
            BadVariantLoadError({False, True, rnd_val2}, 1),
            lambda: bool_loader(1),
        )
    else:
        assert _is_exact_zero(bool_loader(0))
        assert _is_exact_one(bool_loader(1))


def test_coercion_with_none(base_retort):
    # None is checked separately: it does not participate in the
    # 0/1 vs False/True strict coercion confusion
    loader = base_retort.get_loader(
        Literal[0, 1, False, True, None],
    )

    assert _is_exact_zero(loader(0))
    assert _is_exact_one(loader(1))
    assert loader(False) is False
    assert loader(True) is True
    assert loader(None) is None


@pytest.mark.parametrize("bool_first", [True, False])
def test_equal_cases_of_different_types_at_one_retort(base_retort, strict_coercion, bool_first):
    if bool_first:
        bool_loader = base_retort.get_loader(Literal[True])
        int_loader = base_retort.get_loader(Literal[1])
    else:
        int_loader = base_retort.get_loader(Literal[1])
        bool_loader = base_retort.get_loader(Literal[True])

    assert bool_loader(True) is True
    assert _is_exact_one(int_loader(1))

    if strict_coercion:
        raises_exc(
            BadVariantLoadError({True}, 1),
            lambda: bool_loader(1),
        )
        raises_exc(
            BadVariantLoadError({1}, True),
            lambda: int_loader(True),
        )


def test_loader_with_bool_and_enums_and_bytes(base_retort):
    class Enum1(Enum):
        CASE1 = "a"
        CASE2 = "b"

    loader = base_retort.get_loader(
        Literal[True, Enum1.CASE1, b"abc"],
    )

    assert loader(True) is True
    assert loader("a") == Enum1.CASE1
    assert loader("YWJj") == b"abc"

    raises_exc(
        BadVariantLoadError({True, Enum1.CASE1.value, b"abc"}, "b"),
        lambda: loader("b"),
    )


@pytest.mark.parametrize("last_case", ["e", True])
@pytest.mark.parametrize("data", [["a"], {"a": "b"}])
def test_loader_with_unhashable_data(base_retort, last_case, data):
    loader = base_retort.get_loader(
        Literal["a", "b", "c", "d", last_case],
    )

    raises_exc(
        BadVariantLoadError({"a", "b", "c", "d", last_case}, data),
        lambda: loader(data),
    )


def test_loader_with_bytes_and_str_enum(base_retort):
    class StrEnum1(str, Enum):
        CASE1 = "a"

    loader = base_retort.get_loader(
        Literal[b"abc", StrEnum1.CASE1],
    )

    assert loader("YWJj") == b"abc"
    assert loader("a") is StrEnum1.CASE1


def test_loader_with_enums(base_retort):
    retort = base_retort

    class Enum1(Enum):
        CASE1 = 1
        CASE2 = 2

    class Enum2(Enum):
        CASE1 = 1
        CASE2 = 2

    loader = retort.get_loader(
        Literal["a", Enum1.CASE1, 5],
    )

    assert loader("a") == "a"
    assert loader(1) == Enum1.CASE1
    assert loader(5) == 5

    loader = retort.get_loader(
        Literal[Enum1.CASE1, Enum2.CASE2, 10],
    )

    assert loader(1) == Enum1.CASE1
    assert loader(2) == Enum2.CASE2
    assert loader(10) == 10

    raises_exc(
        BadVariantLoadError({Enum1.CASE1.value, Enum2.CASE2.value, 10}, 15),
        lambda: loader(15),
    )


@pytest.mark.parametrize(
    ["input_data", "recipe"],
    [
        ("YWJj", []),
        ("abc", [loader(P[bytes], lambda x: x.encode())]),
    ],
)
def test_loader_with_bytes(
    base_retort,
    input_data: Any,
    recipe: Iterable[Provider],
):
    loader = base_retort.extend(
        recipe=recipe,
    ).get_loader(
        Literal[b"abc"],
    )

    assert loader(input_data) == b"abc"

    raises_exc(
        BadVariantLoadError({b"abc"}, "YWJ"),
        lambda: loader("YWJ"),
    )


def test_loader_with_bytes_and_enums(base_retort):
    class Enum1(Enum):
        CASE1 = 1
        CASE2 = 2

    loader = base_retort.get_loader(
        Literal[b"abc", Enum1.CASE1],
    )

    assert loader("YWJj") == b"abc"
    assert loader(1) == Enum1.CASE1

    raises_exc(
        BadVariantLoadError({b"abc", Enum1.CASE1.value}, "YWJ"),
        lambda: loader("YWJ"),
    )

    raises_exc(
        BadVariantLoadError({b"abc", Enum1.CASE1.value}, 2),
        lambda: loader(2),
    )


def test_dumper_with_enums(base_retort):
    retort = base_retort

    class Enum1(Enum):
        CASE1 = 1
        CASE2 = 2

    class Enum2(Enum):
        CASE1 = 1
        CASE2 = 2

    dumper = retort.get_dumper(
        Literal["a", Enum1.CASE1, 5],
    )

    assert dumper("a") == "a"
    assert dumper(Enum1.CASE1) == 1
    assert dumper(5) == 5

    dumper = retort.get_dumper(
        Literal[Enum1.CASE1, Enum2.CASE2, 10],
    )

    assert dumper(Enum1.CASE1) == 1
    assert dumper(Enum1.CASE2) == 2
    assert dumper(10) == 10

@pytest.mark.parametrize(
    ["expected_data", "recipe"],
    [
        ("YWJj", []),
        ("abc", [dumper(P[bytes], lambda x: x.decode())]),
    ],
)
def test_dumper_with_bytes(base_retort, expected_data: Any, recipe: Iterable[Provider]):
    dumper = base_retort.extend(
        recipe=recipe,
    ).get_dumper(
        Literal[b"abc"],
    )

    assert dumper(b"abc") == expected_data


def test_dumper_with_bytes_and_enums(base_retort):
    class Enum1(Enum):
        CASE1 = 1
        CASE2 = 2

    dumper = base_retort.get_dumper(
        Literal[b"abc", Enum1.CASE1],
    )

    assert dumper(b"abc") == "YWJj"
    assert dumper(Enum1.CASE1) == 1
