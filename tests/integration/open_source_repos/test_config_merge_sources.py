# source: https://github.com/Tishka17/fuente
# Config loader merging several sources (env, YAML, ...). Fields missing in
# all sources keep a `NOT_LOADED` sentinel, and a model-level loader with
# `Chain.FIRST` either fails or silently drops them, depending on the error mode.
from dataclasses import dataclass
from typing import Any, FrozenSet, List, Set, Tuple, TypedDict

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import (
    CannotProvide,
    Chain,
    Mediator,
    NameStyle,
    P,
    Retort,
    as_is_dumper,
    bound,
    loader,
    name_mapping,
)
from adaptix._internal.morphing.constant_length_tuple_provider import ConstantLengthTupleProvider
from adaptix._internal.morphing.iterable_provider import IterableProvider
from adaptix._internal.morphing.model.loader_provider import ModelLoaderProvider
from adaptix._internal.morphing.model.request_filtering import AnyModelLSC
from adaptix._internal.provider.loc_stack_filtering import LocStack
from adaptix._internal.provider.located_request import (
    LocatedRequest,
    LocatedRequestMethodsProvider,
)
from adaptix._internal.provider.location import TypeHintLoc
from adaptix._internal.provider.methods_provider import method_handler
from adaptix._internal.provider.shape_provider import (
    InputShapeRequest,
    provide_generic_resolved_shape,
)
from adaptix.load_error import AggregateLoadError


class Special:
    NOT_LOADED = object()


@dataclass
class DatabaseConfig:
    host: str
    port: int
    pool_size: int = 5


@dataclass
class AppConfig:
    debug: bool
    database: DatabaseConfig


def check_not_parsed_fields(data):
    """Error mode FAIL_NOT_PARSED: raise if some fields were not loaded anywhere"""
    if any(value is Special.NOT_LOADED for value in data.values()):
        raise ValueError("Some fields are not loaded")
    return data


def clean_not_parsed_fields(data):
    """Error mode SKIP_FIELD: silently drop fields that were not loaded"""
    return {key: value for key, value in data.items() if value is not Special.NOT_LOADED}


def make_retort(default_retort, error_check):
    return default_retort.replace(strict_coercion=False).extend(
        recipe=[
            # Model level loader runs first and inspects the raw mapping
            loader(AnyModelLSC(), error_check, Chain.FIRST),
            # Env-like sources provide all values as strings
        ],
    )


@pytest.fixture
def fail_retort(default_retort):
    return make_retort(default_retort, check_not_parsed_fields)


@pytest.fixture
def skip_retort(default_retort):
    return make_retort(default_retort, clean_not_parsed_fields)


# The merged source marks fields missing in all sources with the sentinel
MERGED_SOURCE = {
    "debug": "true",
    "database": {
        "host": "localhost",
        "port": "5432",
    },
}
INCOMPLETE_SOURCE = {
    "debug": "true",
    "database": {
        "host": "localhost",
        "port": "5432",
        # the field was not found in any source, the sentinel is left by the merger
        "pool_size": Special.NOT_LOADED,
    },
}


def test_complete_source_loads(fail_retort):
    assert fail_retort.load(MERGED_SOURCE, AppConfig) == AppConfig(
        debug=True,
        database=DatabaseConfig(host="localhost", port=5432),
    )


def test_fail_mode_raises_on_missing_fields(fail_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{AppConfig.__module__}.AppConfig'>",
            [with_trail(ValueError("Some fields are not loaded"), ["database"])],
        ),
        lambda: fail_retort.load(INCOMPLETE_SOURCE, AppConfig),
    )


def test_skip_mode_drops_missing_fields_to_defaults(skip_retort):
    # With the skip error mode the model loader filters the sentinel out,
    # so the dataclass default takes over
    assert skip_retort.load(INCOMPLETE_SOURCE, AppConfig) == AppConfig(
        debug=True,
        database=DatabaseConfig(host="localhost", port=5432),
    )


# The flat source (`fuente/sources/flat.py`): a nested config is flattened
# into `PREFIX_FIELD` environment keys, `set`/`list`/`tuple` fields are
# loaded from comma-separated strings, and a dumping retort with
# `name_mapping` + `as_is_dumper(~P[...])` turns the model back into the
# flat mapping.
class TypedFlatConfig(TypedDict):
    # the flat source flattens the config into `APP_DB_*` env keys
    # (`_gen_key` joins the prefix and the upper-snake field path)
    app_db_host: str
    app_db_port: int
    # collections arrive as one comma-separated env value
    app_db_hosts: Set[str]
    app_db_tags: List[str]
    app_db_point: Tuple[int, int]
    app_db_allowed: FrozenSet[str]


FLAT_ENV = {
    "APP_DB_HOST": "localhost",
    "APP_DB_PORT": "5432",
    "APP_DB_HOSTS": "a,b,c",
    "APP_DB_TAGS": "x,y",
    "APP_DB_POINT": "1,2",
    "APP_DB_ALLOWED": "read,write",
}


@pytest.fixture
def flat_loading_retort(default_retort):
    return default_retort.replace(strict_coercion=False).extend(
        recipe=[
            # the config is loaded into a flat TypedDict whose keys are
            # the generated env names
            name_mapping(name_style=NameStyle.UPPER_SNAKE),
            # comma-separated collections (Chain.FIRST: the split result is passed
            # to the builtin iterable loader). The predicate lists every collection
            # type that can arrive as a single env value
            loader(P[set, list, tuple, frozenset], lambda s: s.split(","), Chain.FIRST),
            # `set`/`frozenset` dump back as JSON-friendly collections.
            # `list` is bound to the iterable provider as well: on PyPy the
            # model loader provider otherwise wins over the split loader for
            # the plain `list[str]` field and indexes the list as a mapping
            bound(set, IterableProvider(dump_as=list)),
            bound(frozenset, IterableProvider(dump_as=tuple)),
            bound(list, IterableProvider(dump_as=list)),
            # fixed-length tuples are dumped as tuples, not lists
            ConstantLengthTupleProvider(),
            ModelLoaderProvider(),
        ],
    )


# the dumping retort maps each field of the nested model to its env key
FLAT_NAMES = {
    "host": "APP_DB_HOST",
    "port": "APP_DB_PORT",
    "hosts": "APP_DB_HOSTS",
    "tags": "APP_DB_TAGS",
    "point": "APP_DB_POINT",
    "allowed": "APP_DB_ALLOWED",
}


@dataclass
class DbNestedConfig:
    """Nested model dumped into the flat env keys"""

    host: str
    port: int
    hosts: Set[str]
    tags: List[str]
    point: Tuple[int, int]
    allowed: FrozenSet[str]


@pytest.fixture
def flat_dumping_retort(default_retort):
    return default_retort.extend(
        recipe=[
            # the collection dump overrides must precede the model mapping:
            # `bound` matches the field location, `name_mapping` the model location
            bound(set, IterableProvider(dump_as=list)),
            bound(frozenset, IterableProvider(dump_as=tuple)),
            name_mapping(DbNestedConfig, map=FLAT_NAMES),
            as_is_dumper(~P[DbNestedConfig]),
        ],
    )


def test_flat_env_keys_are_loaded_into_nested_config(flat_loading_retort):
    config = flat_loading_retort.load(FLAT_ENV, TypedFlatConfig)
    assert config == TypedFlatConfig(
        app_db_host="localhost",
        app_db_port=5432,
        app_db_hosts={"a", "b", "c"},
        app_db_tags=["x", "y"],
        app_db_point=(1, 2),
        app_db_allowed=frozenset({"read", "write"}),
    )


def test_dumping_retort_restores_flat_env_keys(flat_dumping_retort):
    dumped = flat_dumping_retort.dump(
        DbNestedConfig(
            host="localhost",
            port=5432,
            hosts={"a", "b", "c"},
            tags=["x", "y"],
            point=(1, 2),
            allowed=frozenset({"read", "write"}),
        ),
        DbNestedConfig,
    )
    # the dumping retort maps each field to its generated env key;
    # collections have no stable order, so they are compared as sets
    assert {
        key: set(value) if isinstance(value, (list, tuple, set, frozenset)) else value for key, value in dumped.items()
    } == {
        "APP_DB_HOST": "localhost",
        "APP_DB_PORT": 5432,
        "APP_DB_HOSTS": {"a", "b", "c"},
        "APP_DB_TAGS": {"x", "y"},
        "APP_DB_POINT": {1, 2},
        "APP_DB_ALLOWED": {"read", "write"},
    }


def test_flat_source_roundtrip(flat_loading_retort, flat_dumping_retort):
    # load from flat env, dump back: the flat mapping is restored
    loaded = flat_loading_retort.load(FLAT_ENV, TypedFlatConfig)
    nested = DbNestedConfig(
        host=loaded["app_db_host"],
        port=loaded["app_db_port"],
        hosts=loaded["app_db_hosts"],
        tags=loaded["app_db_tags"],
        point=loaded["app_db_point"],
        allowed=loaded["app_db_allowed"],
    )
    dumped = flat_dumping_retort.dump(nested, DbNestedConfig)
    assert {
        key: set(value) if isinstance(value, (list, tuple, set, frozenset)) else value for key, value in dumped.items()
    } == {
        "APP_DB_HOST": "localhost",
        "APP_DB_PORT": 5432,
        "APP_DB_HOSTS": {"a", "b", "c"},
        "APP_DB_TAGS": {"x", "y"},
        "APP_DB_POINT": {1, 2},
        "APP_DB_ALLOWED": {"read", "write"},
    }


# `fuente/merger_provider.py`: a custom request type (`MergeRequest`) handled
# by a `LocatedRequestMethodsProvider` builds a merger for a model type.
class MergeRequest(LocatedRequest):
    pass


class UseLast:
    def __call__(self, name: str, x: Any, y: Any) -> Any:
        return y


class MergeProvider(LocatedRequestMethodsProvider):
    @method_handler
    def provide_loader(self, mediator: Mediator, request: MergeRequest) -> Any:
        try:
            shape = provide_generic_resolved_shape(
                mediator,
                InputShapeRequest(loc_stack=request.loc_stack),
            )
        except CannotProvide:
            return None
        if not shape:
            return None
        return UseLast()


class MergeRetort(Retort):
    # The retort itself cannot be built from `default_retort` here: the point of
    # the test is that a *custom Retort subclass* adds a provider globally
    # via the `_get_recipe_tail` hook (as `fuente`'s retorts do)

    def _get_recipe_tail(self):
        return (*super()._get_recipe_tail(), MergeProvider())

    def merger(self, tp: Any) -> Any:
        # the merger request is resolved through the recipe, not as a loader
        return self._provide_from_recipe(MergeRequest(loc_stack=LocStack(TypeHintLoc(type=tp))))


def test_merge_provider_provides_merger_for_model():
    # the merger retort resolves a merger for the model; a plain retort
    # cannot provide one
    merger = MergeRetort().merger(DbNestedConfig)
    assert callable(merger)
    # `UseLast` keeps the last source value
    assert merger("field", "first", "last") == "last"
