# source: https://github.com/bomzheg/Shvatka
# Quest game platform: Telegram bot orchestrating real-world quests,
# where level hints are stored as discriminated unions of media types.
# Recipes adapt legacy Telegram file payloads and validate game data.
# The production retort also loads `HintsList` through a custom `parse`
# constructor via `Chain.LAST` (the constructor normalizes and sorts hints).
# Level and game-wide bonus keys (`Conditions`, `GameConditions`) are stored
# as custom `Sequence` wrapper classes instead of bare lists. The retort
# loads them through `ABCProxy`-based proxy recipes that redirect the request
# to `list[...]`, then wraps the parsed list back with a `Chain.LAST` loader.
# `keys` is a dynamic-length tuple on the domain (an ordered document),
# dumped as a JSON list.
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Literal, TypeAlias, Union, overload
from uuid import UUID

import pytest
from tests_helpers import raises_exc, with_trail

from adaptix import Chain, P, dumper, loader, validator
from adaptix._internal.common import TypeHint
from adaptix._internal.morphing.provider_template import ABCProxy
from adaptix.load_error import AggregateLoadError, ValidationLoadError


class HintType(Enum):
    text = "text"
    photo = "photo"
    voice = "voice"
    video = "video"
    gps = "gps"
    venue = "venue"
    contact = "contact"


@dataclass(kw_only=True)
class TgLink:
    file_id: str
    content_type: HintType


@dataclass(kw_only=True)
class FileMetaLightweight:
    guid: str
    original_filename: str
    extension: str
    content_type: HintType | None = field(kw_only=True, default=None)
    file_id: str | None = field(kw_only=True, default=None)
    sha256: str | None = field(kw_only=True, default=None)
    mime_type: str | None = field(kw_only=True, default=None)

    @property
    def tg_link(self) -> TgLink | None:
        if self.file_id is None or self.content_type is None:
            return None
        return TgLink(file_id=self.file_id, content_type=self.content_type)


@dataclass(kw_only=True)
class TextHint:
    text: str
    type: Literal["text"] = "text"


@dataclass(kw_only=True)
class LocationMixin:
    latitude: float
    longitude: float


@dataclass(kw_only=True)
class GpsHint(LocationMixin):
    type: Literal["gps"] = "gps"


@dataclass(kw_only=True)
class VenueHint(LocationMixin):
    title: str
    address: str
    foursquare_id: str | None = None
    type: Literal["venue"] = "venue"


@dataclass(kw_only=True)
class CaptionMixin:
    caption: str | None = None


@dataclass(kw_only=True)
class FileMixin:
    file_guid: str


@dataclass(kw_only=True)
class PhotoHint(CaptionMixin, FileMixin):
    type: Literal["photo"] = "photo"
    show_caption_above_media: bool | None = None
    has_spoiler: bool | None = None


@dataclass(kw_only=True)
class VoiceHint(CaptionMixin, FileMixin):
    type: Literal["voice"] = "voice"


@dataclass(kw_only=True)
class ContactHint:
    phone_number: str
    first_name: str
    last_name: str | None = None
    type: Literal["contact"] = "contact"


AnyHint = Union[
    TextHint,
    GpsHint,
    VenueHint,
    ContactHint,
    PhotoHint,
    VoiceHint,
]


@dataclass
class TimeHint:
    time: int
    hint: List[AnyHint]

    def __post_init__(self) -> None:
        _check_hint_not_empty(self.hint)


@dataclass
class HintsList:
    time_hints: List[TimeHint]

    @classmethod
    def parse(cls, time_hints: List[TimeHint]) -> "HintsList":
        # the production constructor normalizes and sorts hints by time
        return cls(time_hints=sorted(time_hints, key=lambda hint: hint.time))

    # the production `HintsList` is a `Sequence`, the game engine iterates it
    def __iter__(self):
        return iter(self.time_hints)

    def __len__(self) -> int:
        return len(self.time_hints)

    def __getitem__(self, index):
        return self.time_hints[index]

    def get_guids(self) -> list[str]:
        guids = []
        for time_hint in self.time_hints:
            for hint in time_hint.hint:
                if isinstance(hint, FileMixin):
                    guids.extend([hint.file_guid])
        return guids


def _check_hint_not_empty(new_hint) -> None:
    if not new_hint:
        raise ValueError("Empty hint list is not allowed, probably it should be deleted?")


def validate_level_id(level_id: str | None) -> str | None:
    if level_id is None:
        return None
    if not level_id.isidentifier():
        return None
    return level_id


def flatten_legacy_tg_link(data):
    """Old Telegram Bot API revisions used to nest file metadata
    into a `tg_link` object, newer ones send it flat.

    The recipe migrates the legacy shape to the current one
    before the actual loader is applied.
    """
    if not isinstance(data, dict):
        return data
    tg_link = data.get("tg_link")
    if not isinstance(tg_link, dict):
        return data
    data = {k: v for k, v in data.items() if k != "tg_link"}
    data.setdefault("file_id", tg_link.get("file_id"))
    data.setdefault("content_type", tg_link.get("content_type"))
    return data


class ConcreteProxy(ABCProxy):
    # the production retort pins the proxy target itself,
    # ignoring generic args of the abstract type
    def _get_proxy_target(self, tp: TypeHint) -> TypeHint:
        return self._impl


@pytest.fixture
def retort(default_retort):
    return default_retort.extend(
        recipe=[
            loader(FileMetaLightweight, flatten_legacy_tg_link, Chain.FIRST),
            # the production retort builds `HintsList` through the custom `parse`
            # constructor: the model provider is proxied to `list[TimeHint]`,
            # and the `Chain.LAST` loader wraps the parsed list with `parse`
            loader(HintsList, lambda time_hints: HintsList.parse(time_hints), Chain.LAST),
            ConcreteProxy(HintsList, list[TimeHint]),  # internal class, can be broken in next adaptix version
            validator(
                P[HintsList],
                lambda hints: all(hint.time > 0 for hint in hints.time_hints),
                error="time hints must have positive time",
            ),
            validator(
                P[TimeHint].time,
                lambda time: isinstance(time, int) and time > 0,
                error="time must be positive",
            ),
        ],
    )


TEXT_HINT_PAYLOAD = {
    "text": "Точка встречи здесь",
}

FILE_META_LEGACY_PAYLOAD = {
    "guid": "0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c",
    "original_filename": "загадка",
    "extension": ".jpg",
    "tg_link": {
        "file_id": "AgACAgIAAxkBAAI...",
        "content_type": "photo",
    },
}

FILE_META_FLAT_PAYLOAD = {
    "guid": "1e0d5b1f-5c2e-4d3f-8d0b-3f2f807e6c5d",
    "original_filename": "современная_загадка",
    "extension": ".png",
    "file_id": "AgACAgIAAxkBAAJ...",
    "content_type": "photo",
    "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "mime_type": "image/jpeg",
}

GPS_HINT_PAYLOAD = {
    "latitude": 59.938630,
    "longitude": 30.314130,
}

VENUE_HINT_PAYLOAD = {
    "latitude": 59.939095,
    "longitude": 30.315868,
    "title": "Annichkov Bridge",
    "address": " набережная реки Мойки, 20",
    "foursquare_id": "4b573975f964a520707c28e5",
}

CONTACT_HINT_PAYLOAD = {
    "phone_number": "+79991234567",
    "first_name": "Иван",
    "last_name": "Петров",
}

TIME_HINT_PAYLOAD = {
    "time": 150,
    "hint": [
        {
            "type": "text",
            "text": "Первая загадка",
        },
        {
            "type": "photo",
            "caption": "Фото загадки",
            "file_guid": "0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c",
        },
    ],
}

# The production retort proxies `HintsList` to `list[TimeHint]`,
# so the wire shape is a bare list of time hints
SCENARIO_PAYLOAD = [TIME_HINT_PAYLOAD]

UNSORTED_SCENARIO_PAYLOAD = [
    {"time": 150, "hint": [{"type": "text", "text": "Вторая загадка"}]},
    {"time": 5, "hint": [{"type": "text", "text": "Первая загадка"}]},
]


def test_hints_list_is_built_through_parse_loader(retort):
    # the production retort loads `HintsList` via a custom `parse` constructor
    # (`Chain.LAST`): the constructor sorts hints, so unsorted input is normalized
    hints_list = retort.load(UNSORTED_SCENARIO_PAYLOAD, HintsList)
    assert [time_hint.time for time_hint in hints_list.time_hints] == [5, 150]


def test_load_discriminated_union_of_hints(retort):
    assert retort.load(TIME_HINT_PAYLOAD, TimeHint) == TimeHint(
        time=150,
        hint=[
            TextHint(text="Первая загадка"),
            PhotoHint(caption="Фото загадки", file_guid="0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c"),
        ],
    )


def test_load_legacy_and_flat_file_meta(retort):
    # `tg_link` object is flattened into flat fields by the chained loader
    assert retort.load(FILE_META_LEGACY_PAYLOAD, FileMetaLightweight) == FileMetaLightweight(
        guid="0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c",
        original_filename="загадка",
        extension=".jpg",
        content_type=HintType.photo,
        file_id="AgACAgIAAxkBAAI...",
    )

    assert retort.load(FILE_META_FLAT_PAYLOAD, FileMetaLightweight) == FileMetaLightweight(
        guid="1e0d5b1f-5c2e-4d3f-8d0b-3f2f807e6c5d",
        original_filename="современная_загадка",
        extension=".png",
        content_type=HintType.photo,
        file_id="AgACAgIAAxkBAAJ...",
        sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        mime_type="image/jpeg",
    )


def test_load_every_hint_kind(retort):
    assert retort.load(GPS_HINT_PAYLOAD, GpsHint) == GpsHint(latitude=59.93863, longitude=30.31413)
    assert retort.load(VENUE_HINT_PAYLOAD, VenueHint) == VenueHint(
        latitude=59.939095,
        longitude=30.315868,
        title="Annichkov Bridge",
        address=" набережная реки Мойки, 20",
        foursquare_id="4b573975f964a520707c28e5",
    )
    assert retort.load(CONTACT_HINT_PAYLOAD, ContactHint) == ContactHint(
        phone_number="+79991234567",
        first_name="Иван",
        last_name="Петров",
    )


def test_load_full_scenario_with_validators(retort):
    hints_list = retort.load(SCENARIO_PAYLOAD, HintsList)
    assert hints_list.get_guids() == ["0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c"]

    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{TimeHint.__module__}.TimeHint'>",
            [with_trail(ValidationLoadError("time must be positive", -1), ["time"])],
        ),
        lambda: retort.load({"time": -1, "hint": [{"type": "text", "text": "x"}]}, TimeHint),
    )
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{TimeHint.__module__}.TimeHint'>",
            [with_trail(ValidationLoadError("time must be positive", 0), ["time"])],
        ),
        lambda: retort.load({"time": 0, "hint": []}, TimeHint),
    )


def test_dump_roundtrip_of_hints(retort):
    hints_list = retort.load(SCENARIO_PAYLOAD, HintsList)
    # Optional fields are dumped even with `None` values,
    # so the dumped data has more keys than the original payload.
    # `HintsList` is dumped through the same proxy to `list[TimeHint]`
    assert retort.dump(hints_list, list[TimeHint]) == [
        {
            "time": 150,
            "hint": [
                {"text": "Первая загадка", "type": "text"},
                {
                    "caption": "Фото загадки",
                    "file_guid": "0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c",
                    "type": "photo",
                    "show_caption_above_media": None,
                    "has_spoiler": None,
                },
            ],
        },
    ]
    # And the dumped data can be loaded back
    assert retort.load(retort.dump(hints_list, list[TimeHint]), HintsList) == hints_list


def test_validate_level_id():
    assert validate_level_id("first_level") == "first_level"
    assert validate_level_id("not an identifier") is None


SHKey: TypeAlias = str


def unique_keys(keys) -> tuple[SHKey, ...]:
    # in the order the author wrote them: a set would reshuffle them on every
    # dump, since str hashing is randomised per process
    return tuple(dict.fromkeys(keys))


@dataclass(kw_only=True)
class Effects:
    id: UUID
    bonus_minutes: float = 0.0
    level_up: bool = False
    next_level: str | None = None


@dataclass(kw_only=True)
class KeyWinCondition:
    keys: tuple[SHKey, ...]  # all keys are required
    type: Literal["WIN_KEY"] = "WIN_KEY"

    def __post_init__(self) -> None:
        self.keys = unique_keys(self.keys)

    def get_keys(self) -> set[SHKey]:
        return set(self.keys)


@dataclass(kw_only=True)
class KeyEffectsCondition:
    keys: tuple[SHKey, ...]  # all keys are required
    effects: Effects
    type: Literal["EFFECTS_KEY"] = "EFFECTS_KEY"

    def __post_init__(self) -> None:
        self.keys = unique_keys(self.keys)

    def get_keys(self) -> set[SHKey]:
        return set(self.keys)


AnyCondition: TypeAlias = KeyWinCondition | KeyEffectsCondition


class Conditions(Sequence[AnyCondition]):
    def __init__(self, conditions: Sequence[AnyCondition]) -> None:
        self.validate(conditions)
        self.conditions: Sequence[AnyCondition] = conditions

    @staticmethod
    def validate(conditions: Sequence[AnyCondition]) -> None:
        keys: set[SHKey] = set()
        effects_ids: set[UUID] = set()
        win_conditions = 0
        for condition in conditions:
            if isinstance(condition, KeyWinCondition):
                win_conditions += 1
            if repeated := keys.intersection(condition.get_keys()):
                raise ValueError(f"keys exists multiple times: {repeated}")
            keys = keys.union(condition.get_keys())
            if isinstance(condition, KeyEffectsCondition):
                if condition.effects.id in effects_ids:
                    raise ValueError(f"there are duplicate effects with id {condition.effects.id}")
                effects_ids.add(condition.effects.id)
        if win_conditions != 1:
            raise ValueError("Default win condition must be exactly once")

    @overload
    def __getitem__(self, index: int) -> AnyCondition: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[AnyCondition]: ...

    def __getitem__(self, index):
        return self.conditions[index]

    def __len__(self) -> int:
        return len(self.conditions)

    def __iter__(self) -> Iterator[AnyCondition]:
        return iter(self.conditions)

    def __eq__(self, other) -> bool:
        if isinstance(other, Conditions):
            return self.conditions == other.conditions
        if isinstance(other, list):
            return self.conditions == other
        return NotImplemented


class GameConditions(Sequence[KeyEffectsCondition]):
    def __init__(self, conditions: Sequence[KeyEffectsCondition] = ()) -> None:
        self.conditions: list[KeyEffectsCondition] = list(conditions)
        self.validate(self.conditions)

    @staticmethod
    def validate(conditions: Sequence[KeyEffectsCondition]) -> None:
        keys: set[SHKey] = set()
        effects_ids: set[UUID] = set()
        for condition in conditions:
            if condition.effects.level_up or condition.effects.next_level is not None:
                raise ValueError("game-wide keys can't move a team: level up isn't allowed")
            if repeated := keys.intersection(condition.get_keys()):
                raise ValueError(f"game-wide keys exist multiple times: {repeated}")
            keys.update(condition.get_keys())
            if condition.effects.id in effects_ids:
                raise ValueError(f"there are duplicate effects with id {condition.effects.id}")
            effects_ids.add(condition.effects.id)

    @overload
    def __getitem__(self, index: int) -> KeyEffectsCondition: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[KeyEffectsCondition]: ...

    def __getitem__(self, index):
        return self.conditions[index]

    def __iter__(self) -> Iterator[KeyEffectsCondition]:
        return iter(self.conditions)

    def __len__(self) -> int:
        return len(self.conditions)

    def __eq__(self, other) -> bool:
        if isinstance(other, GameConditions):
            return self.conditions == other.conditions
        if isinstance(other, list):
            return self.conditions == other
        return NotImplemented


class Decisions(Sequence):
    """Runtime container over game decisions, iterated by the game engine"""

    def __init__(self, decisions: list) -> None:
        self.decisions = decisions

    def __getitem__(self, index):
        return self.decisions[index]

    def __len__(self) -> int:
        return len(self.decisions)

    def __iter__(self) -> Iterator:
        return iter(self.decisions)

    def get_all(self, *type_: type) -> "Decisions":
        return Decisions([d for d in self.decisions if isinstance(d, type_)])


@dataclass
class GameWideScenario:
    # an object, not the bare list: the next game-wide property is one more key
    conditions: GameConditions = field(default_factory=GameConditions)


@pytest.fixture
def keys_retort(default_retort):
    return default_retort.extend(
        recipe=[
            # an ordered tuple in the domain, a json list on the wire — as when it was a set
            dumper(P[KeyWinCondition].keys, list),
            dumper(P[KeyEffectsCondition].keys, list),
            loader(Conditions, lambda x: Conditions(x), Chain.LAST),
            ConcreteProxy(
                Conditions,
                list[AnyCondition],
            ),  # internal class, can be broken in next adaptix version
            loader(GameConditions, lambda x: GameConditions(x), Chain.LAST),
            ConcreteProxy(
                GameConditions,
                list[KeyEffectsCondition],
            ),  # internal class, can be broken in next adaptix version
        ],
    )


WIN_CONDITION_PAYLOAD = {
    "keys": ["ключ_победы"],
}

EFFECTS_CONDITION_PAYLOAD = {
    "keys": ["ключ_эффекта", "ключ_эффекта"],  # duplicated on purpose, `unique_keys` drops it
    "effects": {
        "id": "8d9f43a2-1b6c-4e5d-9f0a-2c3b4a5d6e7f",
        "bonus_minutes": 5.0,
    },
}

LEVEL_CONDITIONS_PAYLOAD = [
    WIN_CONDITION_PAYLOAD,
    EFFECTS_CONDITION_PAYLOAD,
]

GAME_CONDITIONS_PAYLOAD = [
    {
        "keys": ["бонус_ключа_1"],
        "effects": {
            "id": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
            "bonus_minutes": 10.0,
        },
    },
    {
        "keys": ["бонус_ключа_2"],
        "effects": {
            "id": "f6e5d4c3-b2a1-9876-5432-10fedcba9876",
            "level_up": False,
        },
    },
]


def test_load_conditions_through_sequence_proxy(keys_retort):
    conditions = keys_retort.load(LEVEL_CONDITIONS_PAYLOAD, Conditions)

    # the wrapper is constructed by the `Chain.LAST` loader, not the list provider
    assert isinstance(conditions, Conditions)
    assert conditions == [
        KeyWinCondition(keys=("ключ_победы",)),
        KeyEffectsCondition(
            keys=("ключ_эффекта",),  # the duplicate key was dropped by `unique_keys`
            effects=Effects(id=UUID("8d9f43a2-1b6c-4e5d-9f0a-2c3b4a5d6e7f"), bonus_minutes=5.0),
        ),
    ]
    # the custom iterable protocol works over the loaded object
    assert len(conditions) == 2
    assert [condition.type for condition in conditions] == ["WIN_KEY", "EFFECTS_KEY"]
    # slicing and indexing return the wrapped elements as-is
    assert conditions[0:1] == [KeyWinCondition(keys=("ключ_победы",))]


def test_load_game_conditions_nested_in_scenario(keys_retort):
    scenario = keys_retort.load({"conditions": GAME_CONDITIONS_PAYLOAD}, GameWideScenario)

    assert isinstance(scenario.conditions, GameConditions)
    assert scenario.conditions == GameConditions(
        [
            KeyEffectsCondition(
                keys=("бонус_ключа_1",),
                effects=Effects(id=UUID("a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"), bonus_minutes=10.0),
            ),
            KeyEffectsCondition(
                keys=("бонус_ключа_2",),
                effects=Effects(id=UUID("f6e5d4c3-b2a1-9876-5432-10fedcba9876")),
            ),
        ],
    )
    # decisions over game conditions are a separate runtime iterable
    decisions = Decisions([condition.get_keys() for condition in scenario.conditions])
    assert list(decisions.get_all(set)) == [{"бонус_ключа_1"}, {"бонус_ключа_2"}]


def test_load_game_conditions_rejects_level_up(keys_retort):
    with pytest.raises(ValueError, match="game-wide keys can't move a team: level up isn't allowed"):
        keys_retort.load(
            [{"keys": ["ключ"], "effects": {"id": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", "level_up": True}}],
            GameConditions,
        )


def test_dump_conditions_with_tuple_keys(keys_retort):
    conditions = keys_retort.load(LEVEL_CONDITIONS_PAYLOAD, Conditions)
    assert keys_retort.dump(conditions, list[AnyCondition]) == [
        {
            "keys": ["ключ_победы"],
            "type": "WIN_KEY",
        },
        {
            "keys": ["ключ_эффекта"],
            "effects": {
                "id": "8d9f43a2-1b6c-4e5d-9f0a-2c3b4a5d6e7f",
                "bonus_minutes": 5.0,
                "level_up": False,
                "next_level": None,
            },
            "type": "EFFECTS_KEY",
        },
    ]


def test_conditions_validate_on_load_failure(keys_retort):
    with pytest.raises(ValueError, match="Default win condition must be exactly once"):
        keys_retort.load([EFFECTS_CONDITION_PAYLOAD], Conditions)
