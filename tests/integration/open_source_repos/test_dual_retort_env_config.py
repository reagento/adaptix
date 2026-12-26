# source: https://github.com/reagento/dature
# Declarative config loading on top of adaptix. Keeps two shared base retorts:
# a FAST one (`DebugTrail.DISABLE`) for the happy path and a lazy RICH one
# (`DebugTrail.ALL`) that re-plays the load to produce trailed errors.
# dature validators are adaptix `validator` providers: a collection-wide
# predicate builds an `AggregateLoadError` out of per-element
# `ValidationLoadError`s trailed by the element index.
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import List, TypedDict

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import DebugTrail, Mediator, P, Provider, Retort, dumper, loader, validator
from adaptix._internal.morphing.model.crown_definitions import (
    ExtraCollect,
    ExtraForbid,
    ExtraSaturate,
    InpDictCrown,
)
from adaptix._internal.morphing.model.loader_provider import ModelLoaderProvider
from adaptix._internal.morphing.request_cls import LoaderRequest
from adaptix._internal.provider.request_checkers import AlwaysTrueRequestChecker
from adaptix.load_error import AggregateLoadError, ExtraFieldsLoadError, ValidationLoadError
from adaptix.struct_trail import append_trail, get_trail, render_trail_as_note


def int_from_string(value):
    return int(value)


def timedelta_from_string(value: str) -> timedelta:
    # dature-style config values: "30s", "5m", "1h30m"
    total = timedelta()
    number = ""
    for char in value:
        if char.isdigit() or char == ".":
            number += char
        elif char == "s":
            total += timedelta(seconds=float(number))
            number = ""
        elif char == "m":
            total += timedelta(minutes=float(number))
            number = ""
        elif char == "h":
            total += timedelta(hours=float(number))
            number = ""
        else:
            raise ValueError(f"Unexpected character {char!r} in {value!r}")
    if number:
        raise ValueError(f"Unit is missing in {value!r}")
    return total


def timedelta_to_string(value: timedelta) -> str:
    total_seconds = value.total_seconds()
    if total_seconds == 0:
        return "0s"
    return f"{total_seconds:g}s"


# Values from env-like sources always arrive as strings
STRING_VALUE_LOADERS = (
    loader(int, int_from_string),
    loader(timedelta, timedelta_from_string),
)

DEFAULT_DUMPERS = (dumper(timedelta, timedelta_to_string),)


@dataclass(frozen=True)
class ServerConfig:
    port: int
    timeout: timedelta
    workers: int


class DualRetort:
    """Facade over a FAST retort with a lazy RICH fallback.

    The happy path loads through FAST (~30% cheaper to compile),
    on any failure the load is re-played through RICH to obtain the
    error with the full field-path trail.
    """

    def __init__(self, fast: Retort, rich_factory):
        self._fast = fast
        self._rich_factory = rich_factory
        self.rich_built = False

    def load(self, data, tp):
        try:
            return self._fast.load(data, tp)
        except Exception:
            return self._rich(tp).load(data, tp)

    def _rich(self, tp):
        if not self.rich_built:
            self.rich_built = True
        return self._rich_factory()


@pytest.fixture
def base_fast(default_retort):
    return default_retort.replace(strict_coercion=False, debug_trail=DebugTrail.DISABLE)


@pytest.fixture
def base_rich(default_retort):
    return default_retort.replace(strict_coercion=False)


def build_retort(base) -> Retort:
    return base.extend(recipe=[*STRING_VALUE_LOADERS, *DEFAULT_DUMPERS])


@pytest.fixture
def dual_retort(base_fast, base_rich):
    return DualRetort(build_retort(base_fast), lambda: build_retort(base_rich))


ENV_DATA = {"port": "8080", "timeout": "1h30m", "workers": "4"}
BROKEN_ENV_DATA = {"port": "8080", "timeout": "1x30m", "workers": "4"}


def test_load_config_from_string_values(dual_retort):
    config = dual_retort.load(ENV_DATA, ServerConfig)
    assert config == ServerConfig(port=8080, timeout=timedelta(minutes=90), workers=4)


def test_fast_retort_is_used_on_happy_path(base_fast, base_rich):
    # The RICH retort must not be built unless an error happens
    fresh = DualRetort(build_retort(base_fast), lambda: build_retort(base_rich))
    fresh.load(ENV_DATA, ServerConfig)
    assert not fresh.rich_built


def test_rich_retort_replays_failed_load(base_fast, base_rich):
    fresh = DualRetort(build_retort(base_fast), lambda: build_retort(base_rich))
    # The RICH retort was built lazily, only for the error path,
    # and its error carries the field-path trail
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{ServerConfig.__module__}.ServerConfig'>",
            [
                with_trail(
                    ValueError("Unexpected character 'x' in '1x30m'"),
                    ["timeout"],
                ),
            ],
        ),
        lambda: fresh.load(BROKEN_ENV_DATA, ServerConfig),
    )
    assert fresh.rich_built


def test_dump_config_uses_default_dumpers(dual_retort):
    dumped = dual_retort._fast.dump(ServerConfig(8080, timedelta(minutes=5), 4))
    assert dumped == {"port": 8080, "timeout": "300s", "workers": 4}


@dataclass(frozen=True)
class ClusterConfig:
    endpoints: List[str]


# dature's `V.each(...)` predicate: the whole collection must pass the inner
# predicate, the error aggregates per-element failures trailed by the index
@dataclass(frozen=True)
class PortPredicate:
    def get_validator_func(self):
        def port_in_range(value: str) -> bool:
            return value.isdigit() and 0 < int(value) < 65536

        return port_in_range

    def get_error_message(self) -> str:
        return "port is out of range"


def make_each_provider(location, inner, error_message: str):
    inner_func = inner.get_validator_func()

    def all_pass(val) -> bool:
        return all(inner_func(elem) for elem in val)

    def build_error(val) -> AggregateLoadError:
        sub_errors: list[ValidationLoadError] = []
        for idx, elem in enumerate(val):
            if not inner_func(elem):
                sub = ValidationLoadError(inner.get_error_message(), elem)
                append_trail(sub, idx)
                sub_errors.append(render_trail_as_note(sub))
        return AggregateLoadError(error_message, tuple(sub_errors))

    return validator(location, all_pass, build_error)


@pytest.fixture
def validated_retort(base_rich):
    return base_rich.extend(
        recipe=[
            make_each_provider(
                P[ClusterConfig].endpoints,
                PortPredicate(),
                "each endpoint must contain a valid port",
            ),
        ],
    )


def test_each_validator_passes_on_valid_collection(validated_retort):
    assert validated_retort.load({"endpoints": ["8080", "9090"]}, ClusterConfig) == ClusterConfig(
        endpoints=["8080", "9090"],
    )


def test_each_validator_aggregates_errors_trailed_by_index(validated_retort):
    # every bad element produces its own `ValidationLoadError` trailed
    # by the element index, and they are aggregated into one error
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{ClusterConfig.__module__}.ClusterConfig'>",
            [
                with_trail(
                    AggregateLoadError(
                        "each endpoint must contain a valid port",
                        [
                            with_trail(ValidationLoadError("port is out of range", "99999999"), [1]),
                            with_trail(ValidationLoadError("port is out of range", "abc"), [2]),
                        ],
                    ),
                    ["endpoints"],
                ),
            ],
        ),
        lambda: validated_retort.load({"endpoints": ["8080", "99999999", "abc"]}, ClusterConfig),
    )


# dature's `V.root(...)`: cross-field checks are wired as a plain
# `validator(P[schema], func, message)` bound to the root of the model
# (`create_root_validator_providers` in `dature/validators/base.py`).
@dataclass(frozen=True)
class MailConfig:
    login: str
    password: str


@pytest.fixture
def root_validated_retort(base_rich):
    return base_rich.extend(
        recipe=[
            validator(
                P[MailConfig],
                lambda config: bool(config.password) or not config.login,
                "password must not be empty",
            ),
        ],
    )


def test_root_validator_passes_on_valid_config(root_validated_retort):
    # the credentials are test fixtures, not real secrets
    password = "secret"  # noqa: S105 - test fixture
    assert root_validated_retort.load({"login": "user", "password": password}, MailConfig) == MailConfig(
        login="user",
        password=password,
    )


def test_root_validator_rejects_cross_field_violation(root_validated_retort):
    # the root validator receives the *loaded model*, not the raw mapping;
    # the error is raised at the model location, so it carries an empty trail
    raises_exc(
        ValidationLoadError("password must not be empty", MailConfig(login="user", password="")),
        lambda: root_validated_retort.load({"login": "user", "password": ""}, MailConfig),
    )


# dature's TypedDict support (`dature/providers/typed_dict.py`): a custom
# model loader provider rewrites the dict crown's extra policy — closed
# TypedDicts forbid extra keys, open ones collect them into a nested dict.
class TypedDictLayoutMixin:
    def _fetch_name_layout(self, mediator: Mediator, request, shape):
        layout = super()._fetch_name_layout(mediator, request, shape)
        crown = layout.crown
        if not isinstance(crown, InpDictCrown):
            return layout
        closed = getattr(request.last_loc.type, "__closed__", None)
        if closed is True:
            return replace(layout, crown=replace(crown, extra_policy=ExtraForbid()), extra_move=None)
        if closed is False:

            def saturate(obj, extra):
                obj["extra"] = extra

            return replace(
                layout,
                crown=replace(crown, extra_policy=ExtraCollect()),
                extra_move=ExtraSaturate(saturate),
            )
        return layout


class TypedDictModelLoaderProvider(TypedDictLayoutMixin, ModelLoaderProvider):
    pass


class ClosedCreds(TypedDict):
    login: str
    password: str


# `typing_extensions`-style closed marker; the provider reads it from the class
ClosedCreds.__closed__ = True


class OpenCreds(TypedDict):
    login: str


OpenCreds.__closed__ = False


@pytest.fixture
def typed_dict_retort(default_retort):
    return default_retort.extend(recipe=[TypedDictModelLoaderProvider()])


def test_closed_typed_dict_forbids_extra_keys(typed_dict_retort):
    # the builtin TypedDict loader silently drops extra keys, the provider
    # turns closed TypedDicts into a hard error
    assert typed_dict_retort.load({"login": "a", "password": "b"}, ClosedCreds) == {
        "login": "a",
        "password": "b",
    }
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{ClosedCreds.__module__}.ClosedCreds'>",
            [ExtraFieldsLoadError({"extra"}, {"login": "a", "password": "b", "extra": 1})],
        ),
        lambda: typed_dict_retort.load({"login": "a", "password": "b", "extra": 1}, ClosedCreds),
    )


def test_open_typed_dict_collects_extra_keys(typed_dict_retort):
    # open TypedDicts gather all unmapped keys into the `extra` field
    assert typed_dict_retort.load({"login": "a", "other": 1, "x": 2}, OpenCreds) == {
        "login": "a",
        "extra": {"other": 1, "x": 2},
    }


# dature's alias support (`dature/providers/alias.py`): a custom provider
# wraps the loader handler and rewrites the raw input keys before the
# built-in model loader runs.
class AliasProvider(Provider):
    def __init__(self, field_mapping):
        self._field_mapping = field_mapping

    def _wrap_handler(self, mediator: Mediator, request):
        next_handler = mediator.provide_from_next()
        field_mapping = self._field_mapping

        def aliased_handler(data):
            if isinstance(data, dict):
                data = {field_mapping.get(key, key): value for key, value in data.items()}
            return next_handler(data)

        return aliased_handler

    def get_request_handlers(self):
        return [(LoaderRequest, AlwaysTrueRequestChecker(), self._wrap_handler)]


@pytest.fixture
def aliased_retort(base_rich):
    return base_rich.extend(recipe=[*STRING_VALUE_LOADERS, AliasProvider({"worker_count": "workers"})])


def test_alias_provider_renames_input_keys(aliased_retort):
    assert aliased_retort.load(
        {"port": "8080", "timeout": "300s", "worker_count": "2"},
        ServerConfig,
    ) == ServerConfig(port=8080, timeout=timedelta(minutes=5), workers=2)


def test_error_field_path_is_extracted_with_get_trail(base_rich):
    # dature walks the error tree with `get_trail` to build human-readable
    # messages with the full field path
    try:
        base_rich.extend(recipe=[*STRING_VALUE_LOADERS]).load(BROKEN_ENV_DATA, ServerConfig)
    except AggregateLoadError as e:
        sub_exception = e.exceptions[0]
        assert list(get_trail(sub_exception)) == ["timeout"]
    else:
        raise AssertionError("load must fail")
