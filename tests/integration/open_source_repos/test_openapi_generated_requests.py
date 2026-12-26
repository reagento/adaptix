# source: https://github.com/goduni/unihttp-openapi-generator
# Generates unihttp clients from OpenAPI specs with the adaptix serializer:
# header parameter aliases, `explode=false` arrays joined into comma strings
# and omitted optional parameters.
from dataclasses import dataclass
from typing import Any, Dict, List

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import Omittable, Omitted, as_sentinel, dumper, loader, name_mapping
from adaptix.load_error import AggregateLoadError, TypeLoadError


class JoinedList:
    """A query parameter with `explode=false`: serialized as a comma-joined string"""

    __slots__ = ("items",)

    def __init__(self, items: List[str]):
        self.items = items


@dataclass
class ListPetsQuery:
    limit: Omittable[int] = Omitted()
    # `tags` is sent as "a,b,c" because the spec sets explode=false
    tags: Omittable[JoinedList] = Omitted()


@dataclass
class ListPetsHeader:
    # header parameters are aliased to their HTTP names
    x_request_id: str


@dataclass
class ListPets:
    header: ListPetsHeader
    query: ListPetsQuery


# The generator emits name mappings and dumpers from the spec:
# - header parameter `X-Request-ID` is aliased to the `x_request_id` field
# - optional query parameters use the `Omitted` sentinel
@pytest.fixture
def generated_retort(default_retort):
    return default_retort.extend(
        recipe=[
            as_sentinel(Omitted),
            name_mapping(omit_default=True),
            name_mapping(ListPetsHeader, map={"x_request_id": "X-Request-ID"}),
            dumper(JoinedList, lambda joined: ",".join(joined.items)),
            loader(JoinedList, lambda data: JoinedList(data.split(",")) if data else JoinedList([])),
        ],
    )


def build_list_pet_request(generated_retort, x_request_id: str, **query: Any) -> Dict[str, Any]:
    return generated_retort.dump(
        ListPets(header=ListPetsHeader(x_request_id=x_request_id), query=ListPetsQuery(**query)),
    )


def test_header_param_alias_is_applied(generated_retort):
    dumped = build_list_pet_request(generated_retort, "r1", limit=5, tags=JoinedList(["a", "b"]))
    # header param alias applied
    assert dumped["header"]["X-Request-ID"] == "r1"
    # explode=false array joined into a comma string
    assert dumped["query"]["tags"] == "a,b"
    assert dumped["query"]["limit"] == 5


def test_omitted_optional_params_are_dropped(generated_retort):
    dumped = build_list_pet_request(generated_retort, "r1")
    assert "limit" not in dumped["query"]
    assert "tags" not in dumped["query"]
    assert dumped["query"] == {}


def test_query_roundtrip(generated_retort):
    loaded = generated_retort.load(
        {"header": {"X-Request-ID": "r2"}, "query": {"limit": 10, "tags": "x,y"}},
        ListPets,
    )
    assert loaded.header == ListPetsHeader(x_request_id="r2")
    assert loaded.query.limit == 10
    assert loaded.query.tags.items == ["x", "y"]


def test_invalid_query_param_produces_load_error(generated_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{ListPets.__module__}.ListPets'>",
            [
                with_trail(
                    AggregateLoadError(
                        f"while loading model <class '{ListPetsQuery.__module__}.ListPetsQuery'>",
                        [with_trail(TypeLoadError(int, "not-a-number"), ["limit"])],
                    ),
                    ["query"],
                ),
            ],
        ),
        lambda: generated_retort.load(
            {"header": {"X-Request-ID": "r"}, "query": {"limit": "not-a-number"}},
            ListPets,
        ),
    )
