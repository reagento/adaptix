# source: https://github.com/annetutil/annet
# Network automation tool: converts BGP mesh DTOs into configuration models.
# A duck-typed mapping adapter lets the retort load dataclasses straight from
# arbitrary objects, and field name maps fix legacy names.
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, NewType, Optional

from tests_helpers import raises_exc, with_trail

from adaptix import Chain, Retort, as_is_loader, loader, name_mapping
from adaptix._internal.compat import CompatExceptionGroup

ASN = NewType("ASN", int)


@dataclass
class PeerOptions:
    # The remote system calls this field `asnum`, the model uses `local_as`
    local_as: ASN
    description: Optional[str] = None


@dataclass
class Peer:
    addr: str
    options: PeerOptions


@dataclass
class GlobalOptions:
    as_number: ASN
    router_id: str


class ObjMapping:
    """Duck-typed adapter: reads fields from any object with attributes"""

    def __init__(self, obj: Any):
        self.obj = obj

    def __contains__(self, item: str) -> bool:
        return hasattr(self.obj, item)

    def __getitem__(self, name: str) -> Any:
        return getattr(self.obj, name)

    def get(self, name: str, default: Any = None) -> Any:
        return getattr(self.obj, name, default)


@dataclass
class LegacyDto:
    """DTO of an old system with legacy field names"""

    asnum: int
    description: Optional[str] = None


retort = Retort(
    recipe=[
        # Models can be loaded not only from dicts, but from any mapping-like object
        loader(PeerOptions, ObjMapping, Chain.FIRST),
        loader(GlobalOptions, ObjMapping, Chain.FIRST),
        # `ASN` is a NewType, so it needs an explicit loader
        loader(ASN, ASN),
        # Objects that are already in the target shape pass through untouched
        as_is_loader(Peer),
        name_mapping(
            PeerOptions,
            map={
                "local_as": "asnum",
            },
        ),
    ],
)


def test_load_model_from_object_with_field_map():
    assert retort.load(LegacyDto(asnum=64512, description="peer-1"), PeerOptions) == PeerOptions(
        local_as=ASN(64512),
        description="peer-1",
    )


def test_load_model_from_duck_typed_object():
    assert retort.load(LegacyDto(asnum=64513, description="peer-2"), PeerOptions) == PeerOptions(
        local_as=ASN(64513),
        description="peer-2",
    )


def test_optional_fields_use_mapping_get():
    options = retort.load(LegacyDto(asnum=64514), PeerOptions)
    assert options.description is None


def test_load_global_options():
    assert retort.load(SimpleNamespace(as_number=65000, router_id="10.0.0.1"), GlobalOptions) == GlobalOptions(
        as_number=ASN(65000),
        router_id="10.0.0.1",
    )


def test_as_is_loader_passes_objects_through():
    options = PeerOptions(local_as=ASN(1))
    peer = Peer(addr="10.0.0.2", options=options)
    # The same object is returned without a copy
    assert retort.load(peer, Peer) is peer


def test_invalid_field_produces_error():
    # The custom mapping loader raises a plain exception group, not AggregateLoadError
    # The `AttributeError` message is built from the real object type, because
    # CPython and PyPy name it differently (`'types.SimpleNamespace'` vs `'SimpleNamespace'`)
    try:
        getattr(SimpleNamespace(description="no asnum"), "asnum")  # noqa: B009
    except AttributeError as attribute_error:
        attribute_error_message = str(attribute_error)

    raises_exc(
        CompatExceptionGroup(
            f"while loading model <class '{PeerOptions.__module__}.PeerOptions'>",
            [with_trail(AttributeError(attribute_error_message), ["asnum"])],
        ),
        lambda: retort.load(SimpleNamespace(description="no asnum"), PeerOptions),
    )
