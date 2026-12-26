# source: https://github.com/s3ths1/jobify
"""Adaptation of `jobify`'s pluggable serializer adapters.

`jobify` accepts any object with `load`/`dump` methods as the job serializer;
the docs suggest passing a bare `Retort()` as the adapter. Job payloads here
are `NamedTuple`s with `UUID` and `datetime` fields — adaptix handles both natively.
"""

from datetime import datetime, timezone
from typing import Any, List, NamedTuple
from uuid import UUID

from tests_helpers import raises_exc

from adaptix import Retort
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


class User(NamedTuple):
    id: UUID
    name: str
    created_at: datetime


class RetortAdapter:
    """Mimics jobify's adapter protocol: plain load/dump methods."""

    def __init__(self, retort: Retort) -> None:
        self._retort = retort

    def dump(self, value: Any, tp: Any = None) -> Any:
        return self._retort.dump(value)

    def load(self, data: Any, tp: Any) -> Any:
        return self._retort.load(data, tp)


def make_user() -> User:
    return User(
        UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8"),
        "Ivan Zolo",
        datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc),
    )


def test_named_tuple_is_dumped_to_json_shape(default_retort):
    dumped = default_retort.dump(make_user())
    assert dumped == {
        "id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
        "name": "Ivan Zolo",
        "created_at": "2024-06-01T12:00:00+00:00",
    }


def test_named_tuple_roundtrip_with_explicit_type(default_retort):
    user = make_user()
    loaded = default_retort.load(default_retort.dump(user), User)
    assert loaded == user


def test_list_of_named_tuples_roundtrip(default_retort):
    users = [make_user(), make_user()._replace(name="Anna")]
    dumped = default_retort.dump(users, List[User])
    assert len(dumped) == 2
    assert default_retort.load(dumped, List[User]) == users


def test_adapter_protocol_matches_jobify_usage(default_retort):
    adapter = RetortAdapter(default_retort)
    assert isinstance(adapter.dump(make_user()), dict)
    assert adapter.load(adapter.dump(make_user()), User) == make_user()


def test_missing_field_raises(default_retort):
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{User.__module__}.User'>",
            [NoRequiredFieldsLoadError({"created_at"}, {"id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8", "name": "x"})],
        ),
        lambda: default_retort.load({"id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8", "name": "x"}, User),
    )
