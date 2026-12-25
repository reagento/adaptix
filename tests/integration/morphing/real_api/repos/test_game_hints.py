# source: https://github.com/bomzheg/Shvatka
# Quest game platform: Telegram bot orchestrating real-world quests,
# where level hints are stored as discriminated unions of media types.
# Recipes adapt legacy Telegram file payloads and validate game data.
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Literal, Union

from tests_helpers import raises_exc, with_trail

from adaptix import Chain, P, Retort, loader, validator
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


retort = Retort(
    recipe=[
        loader(FileMetaLightweight, flatten_legacy_tg_link, Chain.FIRST),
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

SCENARIO_PAYLOAD = {
    "time_hints": [TIME_HINT_PAYLOAD],
}


def test_load_discriminated_union_of_hints():
    assert retort.load(TIME_HINT_PAYLOAD, TimeHint) == TimeHint(
        time=150,
        hint=[
            TextHint(text="Первая загадка"),
            PhotoHint(caption="Фото загадки", file_guid="0d9c4a0e-4b1d-4c2e-9c9a-2e1e7f6d5b4c"),
        ],
    )


def test_load_legacy_and_flat_file_meta():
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


def test_load_every_hint_kind():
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


def test_load_full_scenario_with_validators():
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


def test_dump_roundtrip_of_hints():
    hints_list = retort.load(SCENARIO_PAYLOAD, HintsList)
    # Optional fields are dumped even with `None` values,
    # so the dumped data has more keys than the original payload
    assert retort.dump(hints_list) == {
        "time_hints": [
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
        ],
    }
    # And the dumped data can be loaded back
    assert retort.load(retort.dump(hints_list), HintsList) == hints_list


def test_validate_level_id():
    assert validate_level_id("first_level") == "first_level"
    assert validate_level_id("not an identifier") is None
