# source: https://github.com/goduni/unihttp
# HTTP client library: the adaptix serializer builds a retort with the `Omitted`
# sentinel for optional query parameters, a custom dumper for uploaded files
# and keeps `bytes` payloads in a special representation.
from dataclasses import dataclass
from typing import Any, List, TypeVar

from adaptix import Omittable, Omitted, Retort, as_sentinel, dumper, name_mapping

T = TypeVar("T")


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


DEFAULT_RETORT = Retort(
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


def test_sentinel_fields_are_omitted_from_request():
    dumper_ = AdaptixDumper(DEFAULT_RETORT)
    # omitted optional parameters are dropped entirely
    assert dumper_.dump(CreatePetRequest(name="Bob")) == {"name": "Bob"}
    assert dumper_.dump(CreatePetRequest(name="Bob", limit=5)) == {"name": "Bob", "limit": 5}


def test_sentinel_field_is_restored_on_load():
    loader = AdaptixLoader(DEFAULT_RETORT)
    request = loader.load({"name": "Bob"}, CreatePetRequest)
    # Missing fields stay as the `Omitted` sentinel,
    # so the dumper can drop them from the outgoing request
    assert request == CreatePetRequest(name="Bob", limit=Omitted(), attachment=Omitted())


def test_uploaded_file_is_dumped_as_tuple():
    dumped = AdaptixDumper(DEFAULT_RETORT).dump(
        CreatePetRequest(
            name="Bob",
            attachment=UploadedFile(filename="photo.png", payload=b"\x89PNG", content_type="image/png"),
        ),
    )
    assert dumped["attachment"] == ("photo.png", b"\x89PNG", "image/png")


def test_bytes_are_dumped_as_base64_by_default():
    # adaptix dumps `bytes` as base64; unihttp overrides this only for raw markers
    assert DEFAULT_RETORT.dump(b"hello") == "aGVsbG8="
    assert DEFAULT_RETORT.load("aGVsbG8=", bytes) == b"hello"


def test_response_loading_roundtrip():
    loader = AdaptixLoader(DEFAULT_RETORT)
    request = CreatePetRequest(name="Bob", limit=10, tags=["cute"])
    assert loader.load(DEFAULT_RETORT.dump(request), CreatePetRequest) == request
