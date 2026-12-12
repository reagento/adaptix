import builtins
import collections.abc
from collections import defaultdict
from typing import DefaultDict, List

import pytest
from tests_helpers import raises_exc, requires, with_trail

from adaptix import DebugTrail, Retort, default_dict, dumper, loader
from adaptix._internal.compat import CompatExceptionGroup
from adaptix._internal.feature_requirement import HAS_PY_315
from adaptix._internal.morphing.load_error import AggregateLoadError
from adaptix._internal.struct_trail import ItemKey
from adaptix.load_error import TypeLoadError


def string_dumper(data):
    if isinstance(data, str):
        return data
    raise TypeError


@pytest.fixture
def retort():
    return Retort(
        recipe=[
            dumper(str, string_dumper),
        ],
    )


class MyMapping:
    def __init__(self, dct):
        self.dct = dct

    def __getattr__(self, item):
        return getattr(self.dct, item)


@pytest.fixture(params=[dict, *([builtins.frozendict] if HAS_PY_315 else [])])
def mapping_type(request):
    return request.param


def test_loading(retort, mapping_type, strict_coercion, debug_trail):
    loader_ = retort.replace(
        strict_coercion=strict_coercion,
        debug_trail=debug_trail,
    ).get_loader(
        mapping_type[str, str],
    )

    result = loader_({"a": "b", "c": "d"})
    assert type(result) is mapping_type
    assert result == {"a": "b", "c": "d"}
    assert loader_(MyMapping({"a": "b", "c": "d"})) == {"a": "b", "c": "d"}

    raises_exc(
        TypeLoadError(collections.abc.Mapping, 123),
        lambda: loader_(123),
    )

    raises_exc(
        TypeLoadError(collections.abc.Mapping, ["a", "b", "c"]),
        lambda: loader_(["a", "b", "c"]),
    )

    if strict_coercion:
        if debug_trail == DebugTrail.DISABLE:
            raises_exc(
                TypeLoadError(str, 0),
                lambda: loader_({"a": "b", "c": 0}),
            )
            raises_exc(
                TypeLoadError(str, 0),
                lambda: loader_({"a": "b", 0: "d"}),
            )
        elif debug_trail == DebugTrail.FIRST:
            raises_exc(
                with_trail(TypeLoadError(str, 0), ["c"]),
                lambda: loader_({"a": "b", "c": 0}),
            )
            raises_exc(
                with_trail(TypeLoadError(str, 0), [ItemKey(0)]),
                lambda: loader_({"a": "b", 0: "d"}),
            )
        elif debug_trail == DebugTrail.ALL:
            raises_exc(
                AggregateLoadError(
                    f"while loading {mapping_type}",
                    [with_trail(TypeLoadError(str, 0), ["c"])],
                ),
                lambda: loader_({"a": "b", "c": 0}),
            )
            raises_exc(
                AggregateLoadError(
                    f"while loading {mapping_type}",
                    [with_trail(TypeLoadError(str, 0), [ItemKey(0)])],
                ),
                lambda: loader_({"a": "b", 0: "d"}),
            )


def bad_string_loader(data):
    if isinstance(data, str):
        return data
    raise TypeError  # must raise LoadError instance (TypeLoadError)


def test_loader_unexpected_error(retort, mapping_type, strict_coercion, debug_trail):
    loader_ = retort.replace(
        strict_coercion=strict_coercion,
        debug_trail=debug_trail,
    ).extend(
        recipe=[
            loader(str, bad_string_loader),
        ],
    ).get_loader(
        mapping_type[str, str],
    )

    if debug_trail == DebugTrail.DISABLE:
        raises_exc(
            TypeError(),
            lambda: loader_({"a": "b", "c": 0}),
        )
        raises_exc(
            TypeError(),
            lambda: loader_({"a": "b", 0: "d"}),
        )
    elif debug_trail == DebugTrail.FIRST:
        raises_exc(
            with_trail(TypeError(), ["c"]),
            lambda: loader_({"a": "b", "c": 0}),
        )
        raises_exc(
            with_trail(TypeError(), [ItemKey(0)]),
            lambda: loader_({"a": "b", 0: "d"}),
        )
    elif debug_trail == DebugTrail.ALL:
        raises_exc(
            CompatExceptionGroup(
                f"while loading {mapping_type}",
                [with_trail(TypeError(), ["c"])],
            ),
            lambda: loader_({"a": "b", "c": 0}),
        )
        raises_exc(
            CompatExceptionGroup(
                f"while loading {mapping_type}",
                [with_trail(TypeError(), [ItemKey(0)])],
            ),
            lambda: loader_({"a": "b", 0: "d"}),
        )


def test_dumping(retort, mapping_type, debug_trail):
    dumper_ = retort.replace(
        debug_trail=debug_trail,
    ).get_dumper(
        mapping_type[str, str],
    )

    result = dumper_(mapping_type({"a": "b", "c": "d"}))
    assert type(result) is dict
    assert result == {"a": "b", "c": "d"}

    if debug_trail == DebugTrail.FIRST:
        raises_exc(
            with_trail(TypeError(), ["c"]),
            lambda: dumper_({"a": "b", "c": 0}),
        )
        raises_exc(
            with_trail(TypeError(), [ItemKey(0)]),
            lambda: dumper_({"a": "b", 0: "d"}),
        )
    elif debug_trail == DebugTrail.ALL:
        raises_exc(
            CompatExceptionGroup(
                f"while dumping {mapping_type}",
                [with_trail(TypeError(), ["c"])],
            ),
            lambda: dumper_({"a": "b", "c": 0}),
        )
        raises_exc(
            CompatExceptionGroup(
                f"while dumping {mapping_type}",
                [with_trail(TypeError(), [ItemKey(0)])],
            ),
            lambda: dumper_({"a": "b", 0: "d"}),
        )


def test_defaultdict_loading(retort, strict_coercion, debug_trail):
    loader_ = retort.replace(
        strict_coercion=strict_coercion,
        debug_trail=debug_trail,
    ).get_loader(
        DefaultDict[str, str],
    )

    assert loader_({"a": "b", "c": "d"}) == defaultdict(None, {"a": "b", "c": "d"})


def test_defaultdict_loader(retort, strict_coercion, debug_trail):
    default_factory = list
    loader_ = retort.replace(
        strict_coercion=strict_coercion,
        debug_trail=debug_trail,
    ).extend(
        recipe=[
            default_dict(defaultdict, default_factory=default_factory),
        ],
    ).get_loader(DefaultDict[str, List[str]])

    assert loader_({"a": ["b", "c"]}) == defaultdict(list, {"a": ["b", "c"]})
    assert loader_({"a": ["b", "c"]}).default_factory == default_factory


def test_defaultdict_dumping(retort, debug_trail):
    dumper_ = retort.replace(
        debug_trail=debug_trail,
    ).get_dumper(
        DefaultDict[str, str],
    )

    assert dumper_(defaultdict(None, {"a": "b", "c": "d"})) == {"a": "b", "c": "d"}


@requires(HAS_PY_315)
def test_frozendict_round_trip(debug_trail):
    retort = Retort(debug_trail=debug_trail)
    for hint, expected in (
        (builtins.frozendict, {"YQ==": "Yg=="}),
        (builtins.frozendict[bytes, bytes], {b"a": b"b"}),
    ):
        data = {"YQ==": "Yg=="}
        loaded = retort.load(data, hint)
        assert type(loaded) is builtins.frozendict
        assert loaded == expected
        dumped = retort.dump(loaded, hint)
        assert type(dumped) is dict
        assert dumped == data
