# source: https://github.com/K1rL3s/maxo
# MAX messenger bot API library: builds one big retort for all updates and
# API methods. Updates are discriminated by a tag field via custom providers,
# datetimes are transported as UNIX timestamps in milliseconds.
import typing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Dict, Optional, TypeAlias, Union

from adaptix import Chain, P, Provider, Retort, dumper, loader, name_mapping
from adaptix._internal.common import TypeHint
from adaptix._internal.provider.loc_stack_filtering import (
    LocStackChecker,
    OriginSubclassLSC,
    create_loc_stack_checker,
)
from adaptix._internal.provider.loc_stack_tools import find_owner_with_field
from adaptix._internal.provider.provider_wrapper import ConcatProvider
from adaptix.load_error import LoadError


def concat_provider(*providers: Provider) -> Provider:
    return ConcatProvider(*providers)


def is_subclass(class_: type) -> OriginSubclassLSC:
    return OriginSubclassLSC(class_)


class QueryMarker:
    """Marks a field as a query string parameter (as in the unihttp markers)"""


Query: TypeAlias = Annotated[Optional[bool], QueryMarker()]


def get_marker(tp: TypeHint):
    if typing.get_origin(tp) is typing.Annotated:
        for arg in typing.get_args(tp)[1:]:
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


def create_retort() -> Retort:
    return Retort(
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


retort = create_retort()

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


def test_load_typed_update_by_tag():
    assert retort.load(MESSAGE_CREATED_DATA, MaxoUpdate) == MessageCreated(
        message_id=42,
        body="Hello!",
        timestamp=datetime(2024, 6, 2, 3, 46, 40, 123000, tzinfo=timezone.utc),
    )


def test_load_all_update_kinds():
    assert isinstance(retort.load(MESSAGE_CREATED_DATA, MaxoUpdate), MessageCreated)
    assert isinstance(retort.load(MESSAGE_EDITED_DATA, MaxoUpdate), MessageEdited)
    assert isinstance(retort.load({"update_type": "bot_started"}, MaxoUpdate), BotStarted)


def test_dump_update_adds_tag():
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


def test_roundtrip_of_typed_updates():
    moment = datetime(2024, 6, 2, 7, 46, 45, tzinfo=timezone.utc)
    update = MessageCreated(42, "Hello!", moment)
    assert retort.load(retort.dump(update, MessageCreated), MaxoUpdate) == update


def test_query_boolean_dumped_as_string():
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notifications=True), SendMessage)
    assert dumped["disable_notifications"] == "true"
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notifications=False), SendMessage)
    assert dumped["disable_notifications"] == "false"
    # `None` stays `None`, the dumper only matches booleans
    dumped = retort.dump(SendMessage(chat_id=1, text="hi"), SendMessage)
    assert dumped["disable_notifications"] is None


def test_query_annotated_boolean_dumped_as_string():
    # the `for_marker` dumper only fires on fields annotated with the query marker
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notification=True), SendMessage)
    assert dumped["disable_notification"] == "true"
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notification=False), SendMessage)
    assert dumped["disable_notification"] == "false"
    # unannotated fields are left to their own recipe
    dumped = retort.dump(SendMessage(chat_id=1, text="hi", disable_notifications=True), SendMessage)
    assert dumped["disable_notifications"] == "true"  # dumped by the other recipe


# The production retort also sets bot defaults for every method type from a
# disjunction: `P[*typing.get_args(TypesWithDefaults)]` unpacks the union
# members into the predicate. The star expression in a subscript requires
# Python 3.11+, so the equivalent `P[A] | P[B]` disjunction is used here
# (the project supports 3.10).
TypesWithDefaults = Union[SendMessage, MessageCreated]

defaults_retort = Retort(
    recipe=[
        # the default is set for every method type from the disjunction
        dumper(P[SendMessage] | P[MessageCreated], _set_method_defaults, chain=Chain.FIRST),
    ],
)


def test_method_defaults_are_set_for_every_type_in_disjunction():
    # the disjunction predicate matches every member of the union:
    # the dumper fills the default for `SendMessage`
    dumped = defaults_retort.dump(SendMessage(chat_id=1, text="hi"), SendMessage)
    assert dumped["disable_notification"] is False

    # and leaves other members untouched
    dumped = defaults_retort.dump(
        MessageCreated(42, "Hello!", datetime(2024, 6, 2, 7, 46, 40, 123000, tzinfo=timezone.utc)),
        MessageCreated,
    )
    assert dumped == {"message_id": 42, "body": "Hello!", "timestamp": "2024-06-02T07:46:40.123000+00:00"}
