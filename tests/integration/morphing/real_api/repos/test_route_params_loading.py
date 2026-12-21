# source: https://github.com/lubaskin/route-wrapper
# Route wrapper for web frameworks: builds two loaders from one retort:
# the main one for output models and a relaxed one (`strict_coercion=False`)
# for route parameters that arrive as strings.
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, Optional

from adaptix import Retort
from adaptix.load_error import LoadError


class RetortLoader:
    """Adapts `Retort` to the loader protocol expected by the route wrapper"""

    def __init__(self, retort: Retort):
        self._retort = retort
        self._cache: Dict[Any, Any] = {}

    def __call__(self, data: Any, tp):
        try:
            loader = self._cache[tp]
        except KeyError:
            loader = self._cache[tp] = self._retort.get_loader(tp)
        return loader(data)


@dataclass(frozen=True, slots=True)
class PaginationParams:
    page: int
    page_size: int = 20


@dataclass(frozen=True, slots=True)
class UserFilter:
    created_after: Optional[date] = None
    min_age: Optional[int] = None


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    age: int


base_retort = Retort()


def build_loaders(retort: Retort):
    """The route wrapper creates two loaders: for output models and for params.

    Params always come from the URL as strings, so their loader has
    coercion relaxed via `retort.replace(strict_coercion=False)`.
    """
    loader = RetortLoader(retort)
    params_retort = retort.replace(strict_coercion=False)
    params_loader = RetortLoader(params_retort)
    return loader, params_loader


output_loader, params_loader = build_loaders(base_retort)

# Route path and query parameters as they arrive from the web server
RAW_PARAMS = {
    "page": "2",
    "page_size": "50",
}
RAW_FILTER_PARAMS = {
    "created_after": "2024-06-01",
    "min_age": "18",
}


def test_params_are_loaded_with_relaxed_coercion():
    params = params_loader(RAW_PARAMS, PaginationParams)
    assert params == PaginationParams(page=2, page_size=50)


def test_params_loader_accepts_strings_for_typed_fields():
    filter_params = params_loader(RAW_FILTER_PARAMS, UserFilter)
    assert filter_params.created_after == date(2024, 6, 1)
    assert filter_params.min_age == 18


def test_main_loader_still_rejects_strings():
    # The output model loader keeps strict coercion
    try:
        output_loader({"id": "1", "username": "bob", "age": "30"}, User)
    except LoadError:
        pass
    else:
        raise AssertionError("strict retort must reject string values")


def test_invalid_params_raise_load_error():
    try:
        params_loader({"page": "not-a-number"}, PaginationParams)
    except LoadError:
        pass
    else:
        raise AssertionError("invalid params must raise")


def test_retort_replace_does_not_mutate_original():
    relaxed = base_retort.replace(strict_coercion=False)
    # The original retort is untouched
    assert base_retort.load({"id": 1, "username": "bob", "age": 30}, User) == User(1, "bob", 30)
    assert relaxed.load({"page": "1"}, PaginationParams) == PaginationParams(page=1)
