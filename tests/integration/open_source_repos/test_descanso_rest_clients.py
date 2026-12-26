# source: https://github.com/reagento/descanso
"""Adaptation of descanso's REST-client examples (vkapi_example.py, example.py).

descanso builds REST clients from decorated methods and uses adaptix as both
the request-body dumper and the response-body loader. The VK example shows
two retorts side by side: a plain one for bodies and a query-dumper retort
that stringifies bools/ints and joins lists into comma-separated values,
which is what VK's API expects in query strings.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Generic, List, TypeVar

import pytest

from adaptix import Chain, NameStyle, dumper, name_mapping

T = TypeVar("T")


@dataclass
class Response(Generic[T]):
    response: T


@dataclass
class User:
    id: int
    first_name: str
    last_name: str


@dataclass
class UsersSearchResult:
    count: int
    items: List[User]


class GenderQuery(Enum):
    MALE = 2
    FEMALE = 1
    ANY = 9


@pytest.fixture
def query_dumper(default_retort):
    return default_retort.extend(
        recipe=[
            dumper(bool, int),
            dumper(int, str),
            dumper(List[int], lambda values: ",".join(map(str, values)), Chain.LAST),
            dumper(List[str], lambda values: ",".join(values), Chain.LAST),
        ],
    )


def build_query(query_dumper, q: str, *, sort: bool, offset: int, count: int, gender: GenderQuery) -> dict:
    """Mimics descanso's per-parameter query dumping (each value dumped with its type)."""
    params = {
        "q": q,
        "sort": sort,
        "offset": offset,
        "count": count,
        "gender": gender,
    }
    return {name: query_dumper.dump(value, type(value)) for name, value in params.items()}


def test_query_params_are_stringified_for_vk_api(query_dumper):
    # VK expects bools as 0/1 and numbers as strings; enums dump to their value
    assert build_query(query_dumper, "tishka17", sort=False, offset=0, count=20, gender=GenderQuery.MALE) == {
        "q": "tishka17",
        "sort": 0,
        "offset": "0",
        "count": "20",
        "gender": 2,
    }


def test_list_query_params_are_comma_joined(query_dumper):
    assert query_dumper.dump([1, 2, 3], List[int]) == "1,2,3"


def test_list_of_strings_is_comma_joined(query_dumper):
    assert query_dumper.dump(["city", "country"], List[str]) == "city,country"


def test_chain_last_lets_scalars_win_over_list_dumpers(query_dumper):
    # Chain.LAST on the list dumpers must not steal plain int/bool/str values
    assert query_dumper.dump(5, int) == "5"
    assert query_dumper.dump(True, bool) == 1  # noqa: FBT003 - the type argument is literally `bool`
    assert query_dumper.dump("x", str) == "x"


def test_generic_response_is_loaded_from_vk_payload(default_retort):
    payload = {
        "response": {
            "count": 2,
            "items": [
                {"id": 1, "first_name": "Pavel", "last_name": "I"},
                {"id": 2, "first_name": "Anna", "last_name": "K"},
            ],
        },
    }
    assert default_retort.load(payload, Response[UsersSearchResult]) == Response(
        response=UsersSearchResult(
            count=2,
            items=[
                User(id=1, first_name="Pavel", last_name="I"),
                User(id=2, first_name="Anna", last_name="K"),
            ],
        ),
    )


def test_body_retort_uses_camel_case_for_jsonplaceholder(default_retort):
    # The example.py retort maps snake_case fields to the API's camelCase
    camel_retort = default_retort.extend(recipe=[name_mapping(name_style=NameStyle.CAMEL)])

    @dataclass
    class Todo:
        user_id: int
        is_completed: bool = False

    dumped = camel_retort.dump(Todo(user_id=7), Todo)
    assert dumped == {"userId": 7, "isCompleted": False}


def test_dump_requires_an_explicit_type_for_bare_values(query_dumper):
    # descanso always passes the declared parameter type; dumping a bare
    # untyped value still works for primitives, but generic instances need a type
    with pytest.raises(ValueError, match="Cannot infer the actual type"):
        query_dumper.dump([1, 2, 3])
