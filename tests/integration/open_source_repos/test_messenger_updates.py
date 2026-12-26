# source: https://github.com/K1rL3s/maxo
# MAX messenger bot API library: builds one big retort for all updates and
# API methods. Updates are discriminated by a tag field via custom providers,
# datetimes are transported as UNIX timestamps in milliseconds.
from dataclasses import dataclass, fields, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Dict, Optional, TypeAlias, TypeVar, Union

import pytest

from adaptix import Chain, Omittable, Omitted, P, Provider, Retort, as_sentinel, dumper, loader, name_mapping
from adaptix._internal.common import TypeHint
from adaptix._internal.morphing.generic_provider import TypeHintTagsUnwrappingProvider
from adaptix._internal.provider.loc_stack_filtering import (
    LocStackChecker,
    OriginSubclassLSC,
    create_loc_stack_checker,
)
from adaptix._internal.provider.loc_stack_tools import find_owner_with_field
from adaptix._internal.provider.provider_wrapper import ConcatProvider
from adaptix._internal.type_tools.fundamentals import get_generic_args, strip_alias
from adaptix.load_error import LoadError


def concat_provider(*providers: Provider) -> Provider:
    return ConcatProvider(*providers)


def is_subclass(class_: type) -> OriginSubclassLSC:
    return OriginSubclassLSC(class_)


class QueryMarker:
    """Marks a field as a query string parameter (as in the unihttp markers)"""


Query: TypeAlias = Annotated[Optional[bool], QueryMarker()]


def get_marker(tp: TypeHint):
    if strip_alias(tp) is Annotated:
        for arg in get_generic_args(tp)[1:]:
            if isinstance(arg, QueryMarker):
                return arg
    return None


class ForMarkerLocStackChecker(LocStackChecker):
    """Matches loc stacks whose field type is annotated with the marker"""

    def __init__(self, predicate: LocStackChecker | None = None):
        self._predicate = predicate

    def check_loc_stack(self, mediator, loc_stack) -> bool:
        try:
            _, field_loc = find_owner_with_field(loc_stack)
        except ValueError:
            return False
        if get_marker(field_loc.type) is None:
            return False
        return self._predicate is None or self._predicate.check_loc_stack(mediator, loc_stack)


def for_marker(predicate=None) -> LocStackChecker:
    return ForMarkerLocStackChecker(None if predicate is None else create_loc_stack_checker(predicate))


class UpdateType(str, Enum):
    MESSAGE_CREATED = "message_created"
    MESSAGE_EDITED = "message_edited"
    BOT_STARTED = "bot_started"


@dataclass(frozen=True)
class MessageCreated:
    message_id: int
    body: str
    timestamp: datetime


@dataclass(frozen=True)
class MessageEdited:
    message_id: int
    body: str
    edited_at: datetime


@dataclass(frozen=True)
class BotStarted:
    pass


MaxoUpdate = Union[MessageCreated, MessageEdited, BotStarted]


class AttachmentRequestType(Enum):
    IMAGE = "image"
    VIDEO = "video"


@dataclass(frozen=True)
class SendMessage:
    chat_id: int
    text: str
    # MAX API expects booleans in query strings as "true"/"false"
    disable_notifications: Optional[bool] = None
    # query parameters are annotated with the marker, like in the bot methods
    disable_notification: Query = None


def _set_method_defaults(method):
    # bot defaults are filled in for methods that support them
    if isinstance(method, SendMessage) and method.disable_notification is None:
        method = replace(method, disable_notification=False)
    return method


def _load_datetime(time_ms: int) -> datetime:
    try:
        return datetime.fromtimestamp(time_ms / 1000, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        if time_ms > 0:
            return datetime.max.replace(tzinfo=timezone.utc)
        return datetime.min.replace(tzinfo=timezone.utc)


def has_tag_provider(pred, tag: str, value: Any) -> Provider:
    def loader_fn(data: Dict[str, Any]) -> Any:
        if data.get(tag) == value:
            return data
        # A `LoadError` (not a random exception) is required, otherwise the union
        # provider marks the whole load as broken and discards successful results
        raise LoadError(tag, data.get(tag), value)

    def dumper_fn(data: Dict[str, Any]) -> Any:
        data[tag] = value
        return data

    return concat_provider(
        loader(pred, loader_fn, Chain.FIRST),
        dumper(pred, dumper_fn, Chain.LAST),
    )


def create_retort(default_retort) -> Retort:
    return default_retort.extend(
        recipe=[
            has_tag_provider(MessageCreated, "update_type", UpdateType.MESSAGE_CREATED),
            has_tag_provider(MessageEdited, "update_type", UpdateType.MESSAGE_EDITED),
            has_tag_provider(BotStarted, "update_type", UpdateType.BOT_STARTED),
            dumper(P[datetime], lambda time: round(time.timestamp() * 1000)),
            loader(P[datetime], _load_datetime),
            dumper(
                P[SendMessage].disable_notifications,
                lambda flag: None if flag is None else ("true" if flag else "false"),
            ),
            name_mapping(SendMessage, map={"disable_notifications": "disable_notifications"}),
            # all query-annotated booleans are dumped as "true"/"false" strings,
            # all query-annotated sequences as comma-joined strings
            dumper(for_marker(P[bool]), lambda flag: "true" if flag else "false"),
            dumper(for_marker(P[list[str]] | P[list[int]]), lambda seq: ",".join(str(el) for el in seq)),
        ],
    )


@pytest.fixture
def retort(default_retort):
    return create_retort(default_retort)


MESSAGE_CREATED_DATA = {
    "update_type": "message_created",
    "message_id": 42,
    "body": "Hello!",
    "timestamp": 1717300000123,
}

MESSAGE_EDITED_DATA = {
    "update_type": "message_edited",
    "message_id": 42,
    "body": "Hello, world!",
    "edited_at": 1717300005000,
}


def test_load_typed_update_by_tag(retort):
    assert retort.load(MESSAGE_CREATED_DATA, MaxoUpdate) == MessageCreated(
        message_id=42,
        body="Hello!",
        timestamp=datetime(2024, 6, 2, 3, 46, 40, 123000, tzinfo=timezone.utc),
    )


def test_load_all_update_kinds(retort):
    assert isinstance(retort.load(MESSAGE_CREATED_DATA, MaxoUpdate), MessageCreated)
    assert isinstance(retort.load(MESSAGE_EDITED_DATA, MaxoUpdate), MessageEdited)
    assert isinstance(retort.load({"update_type": "bot_started"}, MaxoUpdate), BotStarted)


def test_dump_update_adds_tag(retort):
    update = MessageCreated(42, "Hello!", datetime(2024, 6, 2, 7, 46, 40, 123000, tzinfo=timezone.utc))
    dumped = retort.dump(update, MessageCreated)
    assert dumped["update_type"] == "message_created"
    # datetime is dumped as a UNIX timestamp in milliseconds
    assert dumped["timestamp"] == 1717314400123


def test_datetime_loader_clamps_out_of_range_values():
    # Outdated or broken timestamps are clamped to min/max instead of raising
    assert _load_datetime(10**18) == datetime.max.replace(tzinfo=timezone.utc)
    assert _load_datetime(-(10**18)) == datetime.min.replace(tzinfo=timezone.utc)
    # Valid values are loaded as usual
    assert _load_datetime(0) == datetime(1970, 1, 1, tzinfo=timezone.utc)


def test_roundtrip_of_typed_updates(retort):
    moment = datetime(2024, 6, 2, 7, 46, 45, tzinfo=timezone.utc)
    update = MessageCreated(42, "Hello!", moment)
    assert retort.load(retort.dump(update, MessageCreated), MaxoUpdate) == update


def test_query_boolean_dumped_as_string(retort):
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notifications=True), SendMessage)
    assert dumped["disable_notifications"] == "true"
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notifications=False), SendMessage)
    assert dumped["disable_notifications"] == "false"
    # `None` stays `None`, the dumper only matches booleans
    dumped = retort.dump(SendMessage(chat_id=1, text="hi"), SendMessage)
    assert dumped["disable_notifications"] is None


def test_query_annotated_boolean_dumped_as_string(retort):
    # the `for_marker` dumper only fires on fields annotated with the query marker
    assert retort.dump(SendMessage(chat_id=1, text="hi", disable_notification=True), SendMessage) == {
        "chat_id": 1,
        "text": "hi",
        "disable_notifications": None,
        "disable_notification": "true",
    }
    assert retort.dump(SendMessage(chat_id=1, text="hi", disable_notification=False), SendMessage) == {
        "chat_id": 1,
        "text": "hi",
        "disable_notifications": None,
        "disable_notification": "false",
    }
    # unannotated fields are left to their own recipe
    assert retort.dump(SendMessage(chat_id=1, text="hi", disable_notifications=True), SendMessage) == {
        "chat_id": 1,
        "text": "hi",
        # dumped by the other recipe
        "disable_notifications": "true",
        "disable_notification": None,
    }


# The production retort also sets bot defaults for every method type from a
# disjunction: `P[*get_args(TypesWithDefaults)]` unpacks the union
# members into the predicate. The star expression in a subscript requires
# Python 3.11+, so the equivalent `P[A] | P[B]` disjunction is used here
# (the project supports 3.10).
TypesWithDefaults = Union[SendMessage, MessageCreated]


@pytest.fixture
def defaults_retort(default_retort):
    return default_retort.extend(
        recipe=[
            # the default is set for every method type from the disjunction
            dumper(P[SendMessage] | P[MessageCreated], _set_method_defaults, chain=Chain.FIRST),
        ],
    )


def test_method_defaults_are_set_for_every_type_in_disjunction(defaults_retort):
    # the disjunction predicate matches every member of the union:
    # the dumper fills the default for `SendMessage`
    assert defaults_retort.dump(SendMessage(chat_id=1, text="hi"), SendMessage) == {
        "chat_id": 1,
        "text": "hi",
        "disable_notifications": None,
        "disable_notification": False,
    }

    # and leaves other members untouched
    assert defaults_retort.dump(
        MessageCreated(42, "Hello!", datetime(2024, 6, 2, 7, 46, 40, 123000, tzinfo=timezone.utc)),
        MessageCreated,
    ) == {"message_id": 42, "body": "Hello!", "timestamp": "2024-06-02T07:46:40.123000+00:00"}


# maxo's `Omittable[T] = Omitted()` optional parameters: query parameters
# default to the `Omitted` sentinel, and the method dumper
# (`_omit_none_query_values` in `maxo/_internal/methods/utils.py`) replaces
# explicit `None` values of marked fields with the sentinel so they are
# dropped from the request by the `omit_default` sieve.
_QueryParamT = TypeVar("_QueryParamT")
QueryParam: TypeAlias = Annotated[_QueryParamT, QueryMarker()]


@dataclass(frozen=True)
class GetUpdatesMethod:
    # `Omittable` = `Union[T, Omitted]`; the field default is the sentinel
    timeout: Omittable[int] = Omitted()
    # marked fields live in the query string and accept explicit `None`
    types: QueryParam[Omittable[str]] = Omitted()


def _omit_none_query_values(method: Any) -> Any:
    # replace `None` query parameters with the sentinel; the model dumper's
    # sieve then omits them
    replacements = {
        f.name: Omitted() for f in fields(method) if get_marker(f.type) is not None and getattr(method, f.name) is None
    }
    if not replacements:
        return method
    return replace(method, **replacements)


@pytest.fixture
def sentinel_retort(default_retort):
    return default_retort.extend(
        recipe=[
            # method markers arrive as `Annotated` hints the builtin machinery
            # keeps for the loc stack; unwrapping them lets the field dumper run
            TypeHintTagsUnwrappingProvider(),
            as_sentinel(Omitted),
            name_mapping(omit_default=True),
            dumper(OriginSubclassLSC(GetUpdatesMethod), _omit_none_query_values, chain=Chain.FIRST),
        ],
    )


def test_omittable_defaults_are_dropped_from_request(sentinel_retort):
    # every field keeps its sentinel default, so the query string is empty
    assert sentinel_retort.dump(GetUpdatesMethod(), GetUpdatesMethod) == {}


def test_none_query_value_is_replaced_with_sentinel(sentinel_retort):
    # `types=None` is replaced by the method dumper and dropped by the sieve;
    # the unmarked `timeout` keeps its value
    dumped = sentinel_retort.dump(GetUpdatesMethod(timeout=30, types=None), GetUpdatesMethod)
    assert dumped == {"timeout": 30}


def test_set_query_value_survives_omission(sentinel_retort):
    dumped = sentinel_retort.dump(GetUpdatesMethod(types="a"), GetUpdatesMethod)
    assert dumped == {"types": "a"}


def test_omittable_field_loads_from_empty_payload(sentinel_retort):
    # missing optional parameters load as the sentinel, not as `None`:
    # the caller can distinguish "not provided" from "provided as null"
    assert sentinel_retort.load({}, GetUpdatesMethod) == GetUpdatesMethod()
