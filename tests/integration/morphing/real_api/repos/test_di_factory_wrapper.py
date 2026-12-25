# source: https://github.com/IvanKirpichnikov/retejo
"""Adaptation of `retejo`'s DI factory: a Protocol over `Retort.load/dump`.

The project hides adaptix behind a ``Factory`` protocol so the DI container can
be wired with any serializer; `AdaptixFactory` just delegates to a configured
`Retort`. The protocol's overloads keep the concrete types intact for callers.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol, overload

from tests_helpers import raises_exc, with_trail

from adaptix import P, Retort, loader, name_mapping
from adaptix.load_error import AggregateLoadError, TypeLoadError


@dataclass
class UserDto:
    first_name: str
    last_name: str
    registered_at: datetime


class Factory(Protocol):
    __slots__ = ()

    @overload
    def load(self, data: Any, tp: type, /) -> Any: ...

    def load(self, data: Any, tp: Any, /) -> Any: ...

    @overload
    def dump(self, data: Any, tp: type | None = None, /) -> Any: ...

    def dump(self, data: Any, tp: Any | None = None, /) -> Any: ...


class AdaptixFactory(Factory):
    __slots__ = ("_retort",)

    def __init__(self, retort: Retort) -> None:
        self._retort = retort

    def load(self, data: Any, tp: Any, /) -> Any:
        return self._retort.load(data, tp)

    def dump(self, data: Any, tp: Any | None = None, /) -> Any:
        return self._retort.dump(data, tp)


def build_factory() -> AdaptixFactory:
    return AdaptixFactory(
        Retort(
            recipe=[
                name_mapping(UserDto, map={"first_name": "firstName", "last_name": "lastName", "registered_at": "registeredAt"}),
                loader(datetime, lambda value: datetime.fromisoformat(value)),
            ],
        ),
    )


RAW_PAYLOAD = {
    "firstName": "Ivan",
    "lastName": "Kirpichnikov",
    "registeredAt": "2024-05-01T12:00:00",
}


def test_factory_loads_with_configured_retort():
    assert build_factory().load(RAW_PAYLOAD, UserDto) == UserDto(
        first_name="Ivan",
        last_name="Kirpichnikov",
        registered_at=datetime.fromisoformat("2024-05-01T12:00:00"),
    )


def test_factory_dumps_with_configured_retort():
    user = UserDto("Ivan", "Kirpichnikov", datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))
    dumped = build_factory().dump(user, UserDto)
    assert dumped["registeredAt"].startswith("2024-05-01T12:00:00")


def test_factory_is_swappable_with_plain_retort():
    # The protocol accepts any retort-shaped object; a bare Retort works too
    plain: Factory = AdaptixFactory(Retort())
    user = UserDto("Ivan", "Kirpichnikov", datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))
    dumped = plain.dump(user)
    assert dumped == {"first_name": "Ivan", "last_name": "Kirpichnikov", "registered_at": "2024-05-01T12:00:00+00:00"}


def test_factory_with_field_level_recipe():
    retort = Retort(recipe=[loader(P[UserDto].first_name, lambda value: value.capitalize())])
    factory: Factory = AdaptixFactory(retort)
    assert factory.load(
        {"first_name": "ivan", "last_name": "K", "registered_at": "2024-05-01T12:00:00+00:00"},
        UserDto,
    ) == UserDto(
        first_name="Ivan",
        last_name="K",
        registered_at=datetime.fromisoformat("2024-05-01T12:00:00+00:00"),
    )


def test_factory_propagates_load_errors():
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{UserDto.__module__}.UserDto'>",
            [
                with_trail(TypeLoadError(str, 1), ["firstName"]),
                with_trail(TypeLoadError(str, 2), ["lastName"]),
                with_trail(ValueError("Invalid isoformat string: 'not-a-date'"), ["registeredAt"]),
            ],
        ),
        lambda: build_factory().load({"firstName": 1, "lastName": 2, "registeredAt": "not-a-date"}, UserDto),
    )
