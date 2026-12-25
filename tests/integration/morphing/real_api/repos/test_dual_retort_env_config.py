# source: https://github.com/reagento/dature
# Declarative config loading on top of adaptix. Keeps two shared base retorts:
# a FAST one (`DebugTrail.DISABLE`) for the happy path and a lazy RICH one
# (`DebugTrail.ALL`) that re-plays the load to produce trailed errors.
# dature validators are adaptix `validator` providers: a collection-wide
# predicate builds an `AggregateLoadError` out of per-element
# `ValidationLoadError`s trailed by the element index.
from dataclasses import dataclass
from datetime import timedelta
from typing import List

from tests_helpers import raises_exc, with_trail

from adaptix import DebugTrail, P, Retort, dumper, loader, validator
from adaptix.load_error import AggregateLoadError, ValidationLoadError
from adaptix.struct_trail import append_trail, render_trail_as_note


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


BASE_FAST = Retort(strict_coercion=False, debug_trail=DebugTrail.DISABLE)
BASE_RICH = Retort(strict_coercion=False, debug_trail=DebugTrail.ALL)


def build_retort() -> Retort:
    return BASE_FAST.extend(recipe=[*STRING_VALUE_LOADERS, *DEFAULT_DUMPERS])


dual_retort = DualRetort(build_retort(), lambda: BASE_RICH.extend(recipe=[*STRING_VALUE_LOADERS, *DEFAULT_DUMPERS]))

ENV_DATA = {"port": "8080", "timeout": "1h30m", "workers": "4"}
BROKEN_ENV_DATA = {"port": "8080", "timeout": "1x30m", "workers": "4"}


def test_load_config_from_string_values():
    config = dual_retort.load(ENV_DATA, ServerConfig)
    assert config == ServerConfig(port=8080, timeout=timedelta(minutes=90), workers=4)


def test_fast_retort_is_used_on_happy_path():
    # The RICH retort must not be built unless an error happens
    fresh = DualRetort(build_retort(), lambda: BASE_RICH.extend(recipe=[*STRING_VALUE_LOADERS, *DEFAULT_DUMPERS]))
    fresh.load(ENV_DATA, ServerConfig)
    assert not fresh.rich_built


def test_rich_retort_replays_failed_load():
    fresh = DualRetort(build_retort(), lambda: BASE_RICH.extend(recipe=[*STRING_VALUE_LOADERS, *DEFAULT_DUMPERS]))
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


def test_dump_config_uses_default_dumpers():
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


VALIDATED_RETORT = BASE_RICH.extend(
    recipe=[
        make_each_provider(
            P[ClusterConfig].endpoints,
            PortPredicate(),
            "each endpoint must contain a valid port",
        ),
    ],
)


def test_each_validator_passes_on_valid_collection():
    assert VALIDATED_RETORT.load({"endpoints": ["8080", "9090"]}, ClusterConfig) == ClusterConfig(
        endpoints=["8080", "9090"],
    )


def test_each_validator_aggregates_errors_trailed_by_index():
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
        lambda: VALIDATED_RETORT.load({"endpoints": ["8080", "99999999", "abc"]}, ClusterConfig),
    )
