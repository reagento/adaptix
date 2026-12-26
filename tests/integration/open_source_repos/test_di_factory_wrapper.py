# source: https://github.com/IvanKirpichnikov/retejo
# HTTP client framework built on top of adaptix. The whole "magic" of the
# library is custom providers written on adaptix internals:
# 1. `MethodProvider` (a `BuiltinNameLayoutProvider` subclass) rebuilds the
#    name layout: every field of a method must carry a marker, and the key
#    path of the field is prefixed with the marker name, so fields are split
#    into "Body"/"QueryParam"/"Header"/... sections of the request;
# 2. a "real" omitted provider: `OmittedSievesMaker` adds a sieve that drops
#    any `Omittable` field whose value is `Omitted` when dumping;
# 3. `ForMarkerLocStackChecker`: a custom `LocStackChecker` that matches loc
#    stacks whose field type is annotated with a given marker class, so
#    recipes can be bound to all annotated fields at once.
from abc import ABC
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar, Generic, List, Optional, TypeAlias, TypeVar, Union

import pytest

from adaptix import Chain, Mediator, Omitted, P, Provider, as_sentinel, bound, dumper, name_mapping
from adaptix._internal.model_tools.definitions import NoDefault
from adaptix._internal.morphing.model.crown_definitions import OutFieldCrown, Sieve
from adaptix._internal.morphing.name_layout.base import KeyPath, PathsTo
from adaptix._internal.morphing.name_layout.component import (
    BuiltinExtraMoveAndPoliciesMaker,
    BuiltinSievesMaker,
    BuiltinStructureMaker,
    SievesOverlay,
    apply_lsc,
)
from adaptix._internal.morphing.name_layout.provider import BuiltinNameLayoutProvider
from adaptix._internal.provider.loc_stack_filtering import (
    LocStack,
    LocStackChecker,
    OriginSubclassLSC,
    create_loc_stack_checker,
)
from adaptix._internal.provider.loc_stack_tools import find_owner_with_field
from adaptix._internal.provider.location import FieldLoc
from adaptix._internal.provider.overlay_schema import provide_schema
from adaptix._internal.provider.provider_wrapper import ConcatProvider
from adaptix._internal.type_tools.basic_utils import is_subclass_soft
from adaptix._internal.type_tools.fundamentals import get_generic_args, strip_alias
from adaptix._internal.type_tools.normalize_type import normalize_type
from adaptix._internal.utils import Omittable  # retejo has its own, but the sentinel shape is the same


# `retejo.core.markers.BaseMarker`: a marker is an ABC instance with a `name`
# class attribute; the name becomes the first key of the field path.
class BaseMarker(ABC):
    __slots__ = ()

    name: ClassVar[str]


class QueryParamMarker(BaseMarker):
    __slots__ = ()

    name = "QueryParam"


class HeaderMarker(BaseMarker):
    __slots__ = ()

    name = "Header"


class BodyMarker(BaseMarker):
    __slots__ = ()

    name = "Body"


class HttpMethod:
    """Base class of all request methods (as `retejo.core.entities.Method`)"""


_MarkerValueT = TypeVar("_MarkerValueT")
QueryParam: TypeAlias = Annotated[_MarkerValueT, QueryParamMarker()]
Header: TypeAlias = Annotated[_MarkerValueT, HeaderMarker()]
Body: TypeAlias = Annotated[_MarkerValueT, BodyMarker()]


def get_marker(tp: Any) -> Optional[BaseMarker]:
    """Find a marker instance among the annotations of a type hint"""
    if strip_alias(tp) is Annotated:
        for arg in get_generic_args(tp)[1:]:
            if isinstance(arg, BaseMarker):
                return arg
    return None


def is_omittable_tp(tp: Any) -> bool:
    # `Omitted` may hide deep inside the hint: `Header[Omittable[str]]` is
    # `Annotated[Union[str, Omitted], HeaderMarker()]`, so the check recurses
    origin = strip_alias(tp)
    if origin is Annotated:
        return any(is_omittable_tp(arg) for arg in get_generic_args(tp))
    if origin is Union:
        return any(arg is Omitted for arg in get_generic_args(tp))
    return False


def is_not_omitted(value: Any) -> bool:
    return not isinstance(value, Omitted)


# 2. The "real" omitted provider (as `retejo._internal.providers.omitted`):
# a custom sieves maker that drops `Omittable` fields holding `Omitted`
# from the dumped data, in addition to the builtin `omit_default` sieves.
class OmittedSievesMaker(BuiltinSievesMaker):
    def make_sieves(
        self,
        mediator: Mediator[Any],
        request: Any,
        paths_to_leaves: Any,
    ) -> PathsTo[Sieve]:
        schema = provide_schema(SievesOverlay, mediator, request.loc_stack)
        result = {}
        for path, leaf in paths_to_leaves.items():
            if isinstance(leaf, OutFieldCrown):
                field = request.shape.fields_dict[leaf.id]
                if is_omittable_tp(field.type) or (
                    field.default != NoDefault() and apply_lsc(mediator, request, schema.omit_default, field)
                ):
                    result[path] = self._create_sieve(field)
        return result

    def _create_sieve(self, field: Any) -> Sieve:
        if is_omittable_tp(field.type):
            return lambda obj, value=None: is_not_omitted(obj)
        return super()._create_sieve(field)


class OmittedProvider(BuiltinNameLayoutProvider):
    def __init__(self) -> None:
        super().__init__(
            sieves_maker=OmittedSievesMaker(),
            structure_maker=BuiltinStructureMaker(),
            extra_move_maker=BuiltinExtraMoveAndPoliciesMaker(),
            extra_policies_maker=BuiltinExtraMoveAndPoliciesMaker(),
        )


def omitted_provider() -> Provider:
    return OmittedProvider()


# 1. The marker-based structure maker (as `retejo.marker_tools.MarkerFieldPathMaker`):
# every field of a method must carry a marker, and the field is placed under
# `marker.name` instead of its own name.
class MarkerStructureMaker(BuiltinStructureMaker):
    def _map_fields(
        self,
        mediator: Any,
        request: Any,
        schema: Any,
        extra_move: Any,
    ):
        for field, path in super()._map_fields(
            mediator=mediator,
            request=request,
            schema=schema,
            extra_move=extra_move,
        ):
            if path is None:
                yield field, path
                continue
            marker = get_marker(field.type)
            if marker is None:
                raise ValueError(f"Field {field.id!r} of a method must be marked")
            key_path: KeyPath = (marker.name, *path)
            yield field, key_path


class MethodProvider(BuiltinNameLayoutProvider):
    def __init__(self) -> None:
        super().__init__(
            sieves_maker=OmittedSievesMaker(),
            structure_maker=MarkerStructureMaker(),
            extra_move_maker=BuiltinExtraMoveAndPoliciesMaker(),
            extra_policies_maker=BuiltinExtraMoveAndPoliciesMaker(),
        )


def method_provider() -> Provider:
    # As in `retejo.core.method_provider`: the layout provider is bound to
    # method subclasses, loading treats `Omitted` as a sentinel value and the
    # omitted provider applies the sieves on dumping.
    return ConcatProvider(
        bound(OriginSubclassLSC(HttpMethod), MethodProvider()),
        as_sentinel(Omitted),
        omitted_provider(),
    )


# 3. `ForMarkerLocStackChecker` (as `retejo._internal.predicates.for_marker`):
# matches loc stacks whose field type is annotated with the given marker
# class, combined with an inner predicate.
class ForMarkerLocStackChecker(LocStackChecker):
    def __init__(
        self,
        loc_stack_checker: LocStackChecker,
        marker: type[BaseMarker],
    ) -> None:
        self.marker = marker
        self.loc_stack_checker = loc_stack_checker

    def check_loc_stack(self, mediator: Any, loc_stack: LocStack[FieldLoc]) -> bool:
        try:
            find_owner_with_field(loc_stack)
        except ValueError:
            return False
        _, field_loc = find_owner_with_field(loc_stack)
        marker = get_marker(field_loc.type)
        if marker is None or type(marker) is not self.marker:
            return False
        return self.loc_stack_checker.check_loc_stack(mediator, loc_stack)


def for_marker(marker: type[BaseMarker], predicate: Any = P.ANY) -> LocStackChecker:
    return ForMarkerLocStackChecker(
        marker=marker,
        loc_stack_checker=create_loc_stack_checker(predicate),
    )


@dataclass(frozen=True)
class SendMessage(HttpMethod):
    chat_id: QueryParam[int]
    text: Body[str]
    # query parameters may be absent, but then they are dumped as `null`
    disable_notification: QueryParam[Optional[bool]] = None
    # omitted from the request entirely when the value is `Omitted`
    idempotency_key: Header[Omittable[str]] = Omitted()


@pytest.fixture
def retort(default_retort):
    return default_retort.extend(recipe=[method_provider()])


def test_method_fields_are_split_by_markers(retort):
    dumped = retort.dump(
        SendMessage(chat_id=42, text="hello"),
        SendMessage,
    )
    # marked fields are grouped under their marker names; the section of a
    # fully omitted field is an empty dict (the sieves drop the field, but
    # the branch of the crown stays)
    assert dumped == {
        "QueryParam": {"chat_id": 42, "disable_notification": None},
        "Body": {"text": "hello"},
        "Header": {},
    }


def test_omitted_field_is_not_dumped(retort):
    # `Omitted` values of `Omittable` fields do not reach the request at all,
    # unlike regular `None` values of other fields
    dumped = retort.dump(
        SendMessage(chat_id=42, text="hello", idempotency_key=Omitted()),
        SendMessage,
    )
    assert dumped == {
        "QueryParam": {"chat_id": 42, "disable_notification": None},
        "Body": {"text": "hello"},
        "Header": {},
    }
    dumped = retort.dump(
        SendMessage(chat_id=42, text="hello", idempotency_key="key-1"),
        SendMessage,
    )
    assert dumped == {
        "QueryParam": {"chat_id": 42, "disable_notification": None},
        "Body": {"text": "hello"},
        "Header": {"idempotency_key": "key-1"},
    }


def test_sentinel_roundtrip(retort):
    # `as_sentinel(Omitted)` has no dumper of its own: the dumping side is
    # fully handled by the omitted sieves above, so a dumped payload can be
    # loaded back with the same values (the omitted key falls back to the
    # field default = sentinel), and an explicit `None` stays `None`
    dumped = retort.dump(
        SendMessage(chat_id=42, text="hello", disable_notification=None),
        SendMessage,
    )
    assert retort.load(dumped, SendMessage) == SendMessage(
        chat_id=42,
        text="hello",
        disable_notification=None,
        idempotency_key=Omitted(),
    )


def test_marker_bound_dumper_fires_on_every_marked_field(retort):
    # `for_marker`-bound recipes apply to all fields of the marker at once.
    # The default `Chain.FIRST` is required: with `Chain.LAST` the dumper
    # would fire at every matching location of the loc stack (model, field,
    # union member) and prefix the value repeatedly
    retort_with_dumper = retort.extend(
        recipe=[
            dumper(
                for_marker(HeaderMarker),
                lambda key: f"Bearer {key}",
            ),
        ],
    )
    dumped = retort_with_dumper.dump(
        SendMessage(chat_id=42, text="hello", idempotency_key="key-1"),
        SendMessage,
    )
    assert dumped == {
        "QueryParam": {"chat_id": 42, "disable_notification": None},
        "Body": {"text": "hello"},
        "Header": {"idempotency_key": "Bearer key-1"},
    }


def test_unmarked_field_breaks_method_dump(default_retort):
    @dataclass(frozen=True)
    class BrokenMethod(HttpMethod):
        chat_id: int  # no marker

    # The structure maker refuses to lay out fields without markers:
    # a silent fallback would send malformed requests
    with pytest.raises(ValueError, match="must be marked"):
        default_retort.extend(recipe=[method_provider()]).dump(BrokenMethod(chat_id=1), BrokenMethod)


# 4. The response side (as `retejo.http.mapping_utils`): the HTTP client wraps
# the raw response into an envelope `{"data": ..., "headers": ..., "cookies": ...}`
# (`BaseClient._make_response_load_data`), and `mapping_response_data()` unwraps
# the `data` section with two `name_mapping`s bound to loc-stack predicates.
@dataclass(frozen=True)
class SequenceResult(Generic[_MarkerValueT]):
    """Base of result models wrapping a sequence (as `retejo.core.entities.SequenceResult`)"""

    result: List[_MarkerValueT]


# `retejo._internal.predicates.first_stack_element.FirstStackElementChecker`
# (upstream has a typo in the class name, fixed here) matches loc
# stacks whose *first* (outermost) element is a subclass of the given type.
# It is negated with `~` in the mapping below.
class FirstStackElementChecker(LocStackChecker):
    def __init__(self, tp: Any) -> None:
        self._tp = normalize_type(tp).origin

    def check_loc_stack(self, mediator: Any, loc_stack: LocStack[Any]) -> bool:
        try:
            first = normalize_type(loc_stack[0].type)
        except ValueError:
            return False
        return is_subclass_soft(first.origin, self._tp)


def mapping_response_data() -> Provider:
    return ConcatProvider(
        # a `SequenceResult` model takes its `result` field from the envelope's `data`
        name_mapping(OriginSubclassLSC(SequenceResult), map={"result": "data"}, chain=Chain.LAST),
        # any *plain* model (the first stack element is not a `SequenceResult`)
        # takes its fields from the `data` section; the generated key (`...`)
        # is the field name itself
        name_mapping(map=[(~FirstStackElementChecker(SequenceResult), ("data", ...))], chain=Chain.LAST),
    )


@pytest.fixture
def response_retort(default_retort):
    return default_retort.extend(recipe=[mapping_response_data()])


@dataclass(frozen=True)
class Post:
    id: int
    title: str


@dataclass(frozen=True)
class PostList(SequenceResult[Post]):
    pass


def test_sequence_result_unwraps_the_data_section(response_retort):
    # the client loads the response into the envelope and the mapping pulls
    # the `result` field out of `data`
    assert response_retort.load(
        {"data": [{"id": 1, "title": "t"}], "headers": {}, "cookies": {}},
        PostList,
    ) == PostList(result=[Post(id=1, title="t")])


def test_plain_model_fields_come_from_the_data_section(response_retort):
    # a plain model has no `data`-mapped field of its own, so each of its
    # fields is taken from `data/<field name>` (the negated first-element
    # checker matched, the generated key is the field name)
    assert response_retort.load(
        {"data": {"id": 2, "title": "x"}, "headers": {}, "cookies": {}},
        Post,
    ) == Post(id=2, title="x")
