# source: https://github.com/annetutil/annet
# Network automation tool: converts BGP mesh DTOs into configuration models.
# A duck-typed mapping adapter lets the retort load dataclasses straight from
# arbitrary objects, and field name maps fix legacy names.
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, NewType, Optional

import pytest
from tests_helpers import raises_exc, with_trail
from tests_helpers.pytest_tools import raises_exc_text

from adaptix import Chain, P, as_is_loader, loader, name_mapping
from adaptix._internal.compat import CompatExceptionGroup
from adaptix.conversion import allow_unlinked_optional, get_converter, link, link_constant, link_function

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


@pytest.fixture
def retort(default_retort):
    return default_retort.extend(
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


def test_load_model_from_object_with_field_map(retort):
    assert retort.load(LegacyDto(asnum=64512, description="peer-1"), PeerOptions) == PeerOptions(
        local_as=ASN(64512),
        description="peer-1",
    )


def test_load_model_from_duck_typed_object(retort):
    assert retort.load(LegacyDto(asnum=64513, description="peer-2"), PeerOptions) == PeerOptions(
        local_as=ASN(64513),
        description="peer-2",
    )


def test_optional_fields_use_mapping_get(retort):
    options = retort.load(LegacyDto(asnum=64514), PeerOptions)
    assert options.description is None


def test_load_global_options(retort):
    assert retort.load(SimpleNamespace(as_number=65000, router_id="10.0.0.1"), GlobalOptions) == GlobalOptions(
        as_number=ASN(65000),
        router_id="10.0.0.1",
    )


def test_as_is_loader_passes_objects_through(retort):
    options = PeerOptions(local_as=ASN(1))
    peer = Peer(addr="10.0.0.2", options=options)
    # The same object is returned without a copy
    assert retort.load(peer, Peer) is peer


def test_invalid_field_produces_error(retort):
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


# The netbox storage converts API models into configuration models with
# `get_converter` recipes: one source field can feed several targets, missing
# fields get constants and optional links are confirmed with
# `allow_unlinked_optional` (as in `annet/adapters/netbox/v37/storage.py`).
@dataclass
class ApiVrf:
    description: Optional[str] = None


@dataclass
class ApiDevice:
    name: str
    status: str
    vrf: Optional[ApiVrf] = None


@dataclass
class NetboxDevice:
    hostname: str
    fqdn: str
    breed: str
    # the API has no such field, the converter fills it with an empty list
    interfaces: list = field(default_factory=list)
    # a constant coming from the storage constructor
    storage: Optional[str] = None
    # optional and never linked: allowed by the policy below.
    # `Optional[str]` is kept on purpose (3.10 compatibility), and adaptix
    # always renders the type identically as `Optional[str]` in the error
    # text, so the expected text below does not depend on the Python version
    notes: Optional[str] = None


def get_device_breed(device: ApiDevice) -> str:
    return device.status.upper()


storage = object()  # the `Storage` instance shared by all converters

device_converter = get_converter(
    ApiDevice,
    NetboxDevice,
    recipe=[
        # one source field feeds two target fields
        link(P[ApiDevice].name, P[NetboxDevice].hostname),
        link(P[ApiDevice].name, P[NetboxDevice].fqdn),
        link_function(get_device_breed, P[NetboxDevice].breed),
        link_constant(P[NetboxDevice].interfaces, factory=list),
        link_constant(P[NetboxDevice].storage, value=storage),
        # confirm that the optional `notes` may stay unlinked
        allow_unlinked_optional(P[NetboxDevice].notes),
    ],
)


def test_converter_links_one_field_into_several_targets():
    assert device_converter(ApiDevice(name="router-1", status="active")) == NetboxDevice(
        hostname="router-1",
        # one source field feeds two target fields
        fqdn="router-1",
        breed="ACTIVE",
        interfaces=[],
        storage=storage,
        notes=None,
    )


def test_converter_fills_unavailable_fields_with_constants():
    # `interfaces` is absent in the API model, the factory provides a fresh list;
    # `storage` is the constant from the converter closure
    device = device_converter(ApiDevice(name="router-1", status="active"))
    assert device.interfaces == []
    assert device.storage is storage


def test_allow_unlinked_optional_permits_unlinked_field():
    # `notes` has no link at all; without `allow_unlinked_optional` the
    # converter refuses to build, with the policy it falls back to the default
    assert device_converter(ApiDevice(name="router-1", status="active")).notes is None


def test_unlinked_optional_field_requires_explicit_policy():
    # Control: the same conversion without the policy fails at converter build time;
    # the full error text names the unlinked field and points at the policy.
    # The optional type is substituted through a placeholder: CPython 3.14+
    # renders `Optional[str]` as `str | None`, older CPython and PyPy keep
    # `Optional[str]`; adaptix renders exactly what the runtime prints
    notes_type = NetboxDevice.__annotations__["notes"]
    rendered_notes_type = "str | None" if str(notes_type) == "str | None" else "Optional[str]"

    raises_exc_text(
        lambda: get_converter(
            ApiDevice,
            NetboxDevice,
            recipe=[
                link(P[ApiDevice].name, P[NetboxDevice].hostname),
                link(P[ApiDevice].name, P[NetboxDevice].fqdn),
                link_function(get_device_breed, P[NetboxDevice].breed),
                link_constant(P[NetboxDevice].interfaces, factory=list),
                link_constant(P[NetboxDevice].storage, value=storage),
            ],
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce converter for <Signature (src: {module}.ApiDevice, /) -> {module}.NetboxDevice>
          × Cannot create top-level coercer
          ╰──▷ Cannot create coercer for models. Linkings for some fields are not found
             │ Linking: ‹src: ApiDevice› ──▷ NetboxDevice
             ╰──▷ Cannot find paired field of ‹NetboxDevice.notes: {notes_type}› for linking
                  Note: Current policy forbids unlinked optional fields, so you need to link it to another field or explicitly confirm the desire to skipping using `allow_unlinked_optional`
        """,
        {"{module}": __name__, "{notes_type}": rendered_notes_type},
    )
