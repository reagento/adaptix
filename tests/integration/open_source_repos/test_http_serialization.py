# source: https://github.com/goduni/unihttp
# HTTP client library: the adaptix serializer builds a retort with the `Omitted`
# sentinel for optional query parameters, a custom dumper for uploaded files
# and keeps `bytes` payloads in a special representation.
from dataclasses import dataclass
from typing import Annotated, Any, List, Optional, TypeAlias, TypeVar

import pytest

from adaptix import (
    Omittable,
    Omitted,
    Retort,
    as_sentinel,
    dumper,
    name_mapping,
)
from adaptix._internal.morphing.generic_provider import TypeHintTagsUnwrappingProvider
from adaptix._internal.provider.loc_stack_filtering import LocStackChecker
from adaptix._internal.provider.loc_stack_tools import find_owner_with_field
from adaptix._internal.type_tools.fundamentals import get_generic_args, strip_alias

T = TypeVar("T")


class Marker:
    """Base of unihttp markers (as `unihttp.markers.Marker`)"""

    name: str


class RawMarker(Marker):
    """Marks a field whose `bytes` must stay raw, not be dumped as base64"""

    name = "raw"


Raw: TypeAlias = Annotated[T, RawMarker()]


def get_marker(tp: Any) -> Optional[Marker]:
    if strip_alias(tp) is Annotated:
        for arg in get_generic_args(tp)[1:]:
            if isinstance(arg, Marker):
                return arg
    return None


class ForMarkerLocStackChecker(LocStackChecker):
    """Matches loc stacks whose field type is annotated with any marker"""

    def check_loc_stack(self, mediator, loc_stack) -> bool:
        try:
            _, field_loc = find_owner_with_field(loc_stack)
        except ValueError:
            return False
        return get_marker(field_loc.type) is not None


@dataclass
class UploadedFile:
    """File uploaded via multipart/form-data, dumped as an aiohttp tuple"""

    filename: str
    payload: bytes
    content_type: str | None = None

    def to_tuple(self):
        return (self.filename, self.payload, self.content_type)


@dataclass
class CreatePetRequest:
    name: str
    # Optional query parameters must be omitted from the request entirely
    limit: Omittable[int] = Omitted()
    tags: Omittable[List[str]] = Omitted()
    attachment: Omittable[UploadedFile] = Omitted()


@pytest.fixture
def json_retort(default_retort):
    return default_retort.extend(
        recipe=[
            as_sentinel(Omitted),
            name_mapping(omit_default=True),
            dumper(UploadedFile, lambda file: file.to_tuple()),
        ],
    )


class AdaptixDumper:
    """Dumps requests before they are sent"""

    def __init__(self, retort: Retort):
        self.retort = retort

    def dump(self, obj: Any) -> Any:
        return self.retort.dump(obj)


class AdaptixLoader:
    """Loads responses after they are received"""

    def __init__(self, retort: Retort):
        self.retort = retort

    def load(self, data: Any, tp: type[T]) -> T:
        return self.retort.load(data, tp)


def test_sentinel_fields_are_omitted_from_request(json_retort):
    dumper_ = AdaptixDumper(json_retort)
    # omitted optional parameters are dropped entirely
    assert dumper_.dump(CreatePetRequest(name="Bob")) == {"name": "Bob"}
    assert dumper_.dump(CreatePetRequest(name="Bob", limit=5)) == {"name": "Bob", "limit": 5}


def test_sentinel_field_is_restored_on_load(json_retort):
    loader = AdaptixLoader(json_retort)
    request = loader.load({"name": "Bob"}, CreatePetRequest)
    # Missing fields stay as the `Omitted` sentinel,
    # so the dumper can drop them from the outgoing request
    assert request == CreatePetRequest(name="Bob", limit=Omitted(), attachment=Omitted())


def test_uploaded_file_is_dumped_as_tuple(json_retort):
    dumped = AdaptixDumper(json_retort).dump(
        CreatePetRequest(
            name="Bob",
            attachment=UploadedFile(filename="photo.png", payload=b"\x89PNG", content_type="image/png"),
        ),
    )
    assert dumped["attachment"] == ("photo.png", b"\x89PNG", "image/png")


def test_bytes_are_dumped_as_base64_by_default(json_retort):
    # adaptix dumps `bytes` as base64; unihttp overrides this only for raw markers
    assert json_retort.dump(b"hello") == "aGVsbG8="
    assert json_retort.load("aGVsbG8=", bytes) == b"hello"


@dataclass
class UploadRequest:
    name: str
    # raw payload: the marker-bound dumper keeps `bytes` as-is
    payload: Raw[bytes]


# The production retort (`unihttp/serializers/adaptix/serialize.py`):
# `bytes` dumps to base64 by default, but the recipe restores raw dumping
# for fields marked with `RawMarker`; `TypeHintTagsUnwrappingProvider`
# keeps the `Annotated` hints available for the marker loc-stack checker.
@pytest.fixture
def unipet_retort(default_retort):
    return default_retort.extend(
        recipe=[
            as_sentinel(Omitted),
            TypeHintTagsUnwrappingProvider(),
            dumper(UploadedFile, lambda file: file.to_tuple()),
            # bytes dumps to base64 by default, but here it must stay raw
            dumper(ForMarkerLocStackChecker(), lambda x: x),
        ],
    )


def test_raw_marker_keeps_bytes_raw(unipet_retort):
    # without the marker the payload would be base64-encoded
    dumped = unipet_retort.dump(UploadRequest(name="f", payload=b"\x89PNG"), UploadRequest)
    assert dumped == {"name": "f", "payload": b"\x89PNG"}


def test_unmarked_bytes_are_still_base64(unipet_retort):
    # control: the marker-bound dumper does not touch unmarked fields
    @dataclass
    class PlainRequest:
        payload: bytes

    assert unipet_retort.dump(PlainRequest(payload=b"hello"), PlainRequest) == {"payload": "aGVsbG8="}


def test_response_loading_roundtrip(json_retort):
    loader = AdaptixLoader(json_retort)
    request = CreatePetRequest(name="Bob", limit=10, tags=["cute"])
    assert loader.load(json_retort.dump(request), CreatePetRequest) == request
