# source: https://github.com/Tishka17/fuente
# Config loader merging several sources (env, YAML, ...). Fields missing in
# all sources keep a `NOT_LOADED` sentinel, and a model-level loader with
# `Chain.FIRST` either fails or silently drops them, depending on the error mode.
from dataclasses import dataclass

from tests_helpers import raises_exc, with_trail

from adaptix import Chain, Retort, loader
from adaptix._internal.morphing.model.request_filtering import AnyModelLSC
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


def build_retort(error_check) -> Retort:
    return Retort(
        recipe=[
            # Model level loader runs first and inspects the raw mapping
            loader(AnyModelLSC(), error_check, Chain.FIRST),
            # Env-like sources provide all values as strings
        ],
        strict_coercion=False,
    )


fail_retort = build_retort(check_not_parsed_fields)
skip_retort = build_retort(clean_not_parsed_fields)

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


def test_complete_source_loads():
    config = fail_retort.load(MERGED_SOURCE, AppConfig)
    assert config.debug is True
    assert config.database.host == "localhost"
    assert config.database.port == 5432
    assert config.database.pool_size == 5


def test_fail_mode_raises_on_missing_fields():
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{AppConfig.__module__}.AppConfig'>",
            [with_trail(ValueError("Some fields are not loaded"), ["database"])],
        ),
        lambda: fail_retort.load(INCOMPLETE_SOURCE, AppConfig),
    )


def test_skip_mode_drops_missing_fields_to_defaults():
    # With the skip error mode the model loader filters the sentinel out,
    # so the dataclass default takes over
    config = skip_retort.load(INCOMPLETE_SOURCE, AppConfig)
    assert config.debug is True
    assert config.database.pool_size == 5
