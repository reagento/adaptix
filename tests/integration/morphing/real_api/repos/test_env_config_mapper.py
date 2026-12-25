# source: https://github.com/VsevolodChaplanov/mcp-cpp-standard
# MCP server for the C++ standard: loads its configuration from environment
# variables through a retort built per config type with a generated name map.
from dataclasses import dataclass, field
from typing import Any, Dict, List

from tests_helpers import raises_exc, with_cause, with_trail

from adaptix import P, Retort, name_mapping
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError, ValueLoadError


class ConfigLoadError(Exception):
    def __init__(self, config_type, errors):
        self.config_type = config_type
        self.errors = errors
        super().__init__(f"Failed to load {config_type.__name__}: {', '.join(str(e) for e in errors)}")


@dataclass(frozen=True)
class StdConfig:
    standard_version: str
    compiler: str
    build_type: str = "Release"
    enabled_features: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    max_connections: int = 100
    verbose: bool = False


def extract_config_map(config_type) -> Dict[str, str]:
    """Builds a map from environment variable names to dataclass fields.

    `MCPP_STD_STANDARD_VERSION` maps to `StdConfig.standard_version`, etc.
    """
    mapping = {}
    for field_name in config_type.__dataclass_fields__:
        # `map` binds a field name to its name in the source data
        mapping[field_name] = "MCPP_" + field_name.upper()
    return mapping


def create_config_mapper(config_type) -> Retort:
    # Non-strict coercion allows string-to-int/bool conversion for env vars
    return Retort(
        strict_coercion=False,
        recipe=[
            name_mapping(P[config_type], map=extract_config_map(config_type)),
        ],
    )


std_mapper = create_config_mapper(StdConfig)
server_mapper = create_config_mapper(ServerConfig)


def load_config(mapper: Retort, *, dst, **environment: Any):
    try:
        return mapper.load(environment, dst)
    except AggregateLoadError as error:
        raise ConfigLoadError(dst, error.exceptions) from error


ENVIRONMENT = {
    "MCPP_STANDARD_VERSION": "c++23",
    "MCPP_COMPILER": "clang++",
    "MCPP_BUILD_TYPE": "Debug",
    "MCPP_ENABLED_FEATURES": ["modules", "coroutines"],
}

SERVER_ENVIRONMENT = {
    "MCPP_HOST": "127.0.0.1",
    "MCPP_PORT": "8080",
    "MCPP_MAX_CONNECTIONS": "256",
    "MCPP_VERBOSE": "true",
}


def test_load_config_from_environment():
    config = load_config(std_mapper, dst=StdConfig, **ENVIRONMENT)
    assert config.standard_version == "c++23"
    assert config.compiler == "clang++"
    assert config.build_type == "Debug"
    assert config.enabled_features == ["modules", "coroutines"]


def test_defaults_are_applied_for_missing_variables():
    config = load_config(
        std_mapper,
        dst=StdConfig,
        MCPP_STANDARD_VERSION="c++20", MCPP_COMPILER="g++",
    )
    assert config.build_type == "Release"
    assert config.enabled_features == []


def test_env_strings_are_coerced_to_typed_values():
    config = load_config(server_mapper, dst=ServerConfig, **SERVER_ENVIRONMENT)
    assert config.port == 8080
    assert config.max_connections == 256
    assert config.verbose is True


def test_unmapped_variables_are_ignored():
    config = load_config(server_mapper, dst=ServerConfig, **SERVER_ENVIRONMENT, MCPP_UNKNOWN="x")
    assert config.host == "127.0.0.1"


def test_load_failure_is_wrapped_into_config_error():
    error = raises_exc(
        with_cause(
            ConfigLoadError(
                ServerConfig,
                [
                    NoRequiredFieldsLoadError({"MCPP_HOST"}, {"MCPP_PORT": "not-a-port"}),
                    with_trail(ValueLoadError("Bad string format", "not-a-port"), ["MCPP_PORT"]),
                ],
            ),
            AggregateLoadError(
                f"while loading model <class '{ServerConfig.__module__}.ServerConfig'>",
                [
                    NoRequiredFieldsLoadError({"MCPP_HOST"}, {"MCPP_PORT": "not-a-port"}),
                    with_trail(ValueLoadError("Bad string format", "not-a-port"), ["MCPP_PORT"]),
                ],
            ),
        ),
        lambda: load_config(server_mapper, dst=ServerConfig, MCPP_PORT="not-a-port"),
    )
    assert error.config_type is ServerConfig
