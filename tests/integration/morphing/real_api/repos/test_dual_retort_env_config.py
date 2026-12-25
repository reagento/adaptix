# source: https://github.com/reagento/dature
# Declarative config loading on top of adaptix. Keeps two shared base retorts:
# a FAST one (`DebugTrail.DISABLE`) for the happy path and a lazy RICH one
# (`DebugTrail.ALL`) that re-plays the load to produce trailed errors.
from dataclasses import dataclass
from datetime import timedelta

from tests_helpers import raises_exc, with_trail

from adaptix import DebugTrail, Retort, dumper, loader
from adaptix.load_error import AggregateLoadError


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

DEFAULT_DUMPERS = (
    dumper(timedelta, timedelta_to_string),
)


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
