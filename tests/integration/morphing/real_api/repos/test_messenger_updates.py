# source: https://github.com/K1rL3s/maxo
# MAX messenger bot API library: builds one big retort for all updates and
# API methods. Updates are discriminated by a tag field via custom providers,
# datetimes are transported as UNIX timestamps in milliseconds.
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional, Union

from adaptix import Chain, P, Provider, Retort, dumper, loader, name_mapping
from adaptix._internal.provider.loc_stack_filtering import OriginSubclassLSC
from adaptix._internal.provider.provider_wrapper import ConcatProvider
from adaptix.load_error import LoadError


def concat_provider(*providers: Provider) -> Provider:
    return ConcatProvider(*providers)


def is_subclass(class_: type) -> OriginSubclassLSC:
    return OriginSubclassLSC(class_)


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
    assert _load_datetime(-10**18) == datetime.min.replace(tzinfo=timezone.utc)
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
