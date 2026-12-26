# source: https://github.com/Arutemu64/fangen
# Event management client: DTOs of the Cosplay2 REST API with StrEnum statuses
# and recursive plan trees loaded with `strict_coercion=False`.
# Also uses `NameStyle.CAMEL` mapping like https://github.com/reagento/descanso
# does for JSON-RPC APIs.
import json
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

import pytest

from adaptix import NameStyle, name_mapping


class ValueType(Enum):
    TEXT = "text"
    PHONE = "phone"
    TEXTAREA = "textarea"
    LINK = "link"
    CHECKBOX = "checkbox"
    USER = "user"
    DURATION = "duration"
    IMAGE = "image"
    SELECT = "select"
    NUM = "num"
    FILE = "file"


class RequestStatus(Enum):
    PENDING = "pending"
    WAITING = "waiting"
    MATERIALS = "materials"
    REVIEW = "review"
    APPROVED = "approved"
    DISAPPROVED = "disapproved"


class PlanNodeType(Enum):
    PLACE = "place"
    DAY = "day"
    EVENT = "event"
    TOPIC = "topic"
    REQUEST = "request"
    BREAK = "break"


@dataclass(frozen=True, slots=True, kw_only=True)
class TopicDTO:
    id: int
    event_id: int
    url_code: str
    card_code: str
    title: str
    order: int


@dataclass(frozen=True, slots=True)
class TopicSectionDTO:
    id: int
    topic_id: int
    title: str
    order: int


@dataclass(frozen=True, slots=True)
class TopicFieldDTO:
    id: int
    section_id: int
    title: str
    order: int
    type: ValueType


@dataclass(frozen=True, slots=True)
class TopicWithFieldsDTO:
    topic: TopicDTO
    topic_sections: List[TopicSectionDTO]
    topic_fields: List[TopicFieldDTO]


@dataclass(frozen=True, slots=True)
class RequestDTO:
    id: int
    topic_id: int
    number: int
    status: RequestStatus
    update_time: str
    user_id: int
    user_title: str
    voting_number: Optional[int]
    voting_title: Optional[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class PlanNodeDTO:
    uid: str
    type: PlanNodeType
    title: str

    request_length: Optional[int] = None
    time_start: Optional[int] = None
    time_end: Optional[int] = None

    request_id: Optional[int] = None
    topic_id: Optional[int] = None

    # Recursive tree: each node may have children
    nodes: Optional[List["PlanNodeDTO"]] = None


# The API sends enum values as strings and may send `null` for
# optional integers, so coercion is relaxed
@pytest.fixture
def client_retort(default_retort):
    return default_retort.replace(strict_coercion=False)


# JSON-RPC style API with camelCase field names
@pytest.fixture
def json_rpc_retort(default_retort):
    return default_retort.replace(strict_coercion=False).extend(
        recipe=[
            name_mapping(name_style=NameStyle.CAMEL),
        ],
    )


@dataclass
class Transaction:
    block_hash: str
    block_number: str
    from_: str
    chain_id: str
    transaction_index: str


TOPIC_LIST_RESPONSE = [
    {"id": 101, "eventId": 5, "urlCode": "main", "cardCode": "M1", "title": "Главная тема", "order": 1},
]

TOPIC_WITH_FIELDS_RESPONSE = {
    "topic": {
        "id": 101,
        "event_id": 5,
        "url_code": "main",
        "card_code": "M1",
        "title": "Главная тема",
        "order": 1,
    },
    "topic_sections": [
        {"id": 201, "topic_id": 101, "title": "Быт", "order": 1},
        {"id": 202, "topic_id": 101, "title": "Программа", "order": 2},
    ],
    "topic_fields": [
        {"id": 301, "section_id": 201, "title": "Номер телефона", "order": 1, "type": "phone"},
        {"id": 302, "section_id": 202, "title": "Фотоотчёт", "order": 1, "type": "image"},
        {"id": 303, "section_id": 202, "title": "Комментарий", "order": 2, "type": "textarea"},
    ],
}

PLAN_RESPONSE = [
    {
        "uid": "node-1",
        "type": "event",
        "title": "День первый",
        "time_start": 1717300000,
        "time_end": 1717386400,
        "nodes": [
            {
                "uid": "node-1-1",
                "type": "day",
                "title": "Утро",
                "time_start": 1717300000,
                "time_end": 1717310000,
                "nodes": [
                    {
                        "uid": "node-1-1-1",
                        "type": "request",
                        "title": "Заявка на трансфер",
                        "request_id": 501,
                        "request_length": 3,
                    },
                ],
            },
            {
                "uid": "node-1-2",
                "type": "break",
                "title": "Обед",
            },
        ],
    },
]

REQUEST_LIST_RESPONSE = [
    {
        "id": 501,
        "topicId": 101,
        "number": 12,
        "status": "waiting",
        "updateTime": "2024-06-03 10:00:00",
        "userId": 77,
        "userTitle": "Иван",
        "votingNumber": None,
        "votingTitle": None,
    },
]

ETHEREUM_TX_RESPONSE = {
    "blockHash": "0x05f71e1b2cb4f03e547739db15d080fd30c989eda04d37ce6264c5686e0722c9",
    "blockNumber": "0x1234abcd",
    "from": "0x4e3f3ce39af0bdb09f114e38a6e746f41134e882",
    "chainId": "0x1",
    "transactionIndex": "0x1a",
    "to": "0x5a0b54d5dc17e0aadc383d2db43b0a0d3e029c4c",
    "gas": "0x5208",
}


def load_topic_list(json_rpc_retort, data: List[Dict[str, Any]]) -> List[TopicDTO]:
    # The real client loads topics with camelCase keys via `NameStyle.CAMEL`
    return json_rpc_retort.load(data, List[TopicDTO])


def load_plan(client_retort, data: Any) -> List[PlanNodeDTO]:
    # The plan arrives as a JSON string inside the HTTP response
    return client_retort.load(json.loads(data), List[PlanNodeDTO])


def load_topic_with_fields(client_retort, data: Dict[str, Any]) -> TopicWithFieldsDTO:
    return client_retort.load(data, TopicWithFieldsDTO)


def load_requests(json_rpc_retort, data: List[Dict[str, Any]]) -> List[RequestDTO]:
    return json_rpc_retort.load(data, List[RequestDTO])


def test_load_topic_list_with_camel_case(json_rpc_retort):
    topics = load_topic_list(json_rpc_retort, TOPIC_LIST_RESPONSE)
    assert topics == [
        TopicDTO(
            id=101,
            event_id=5,
            url_code="main",
            card_code="M1",
            title="Главная тема",
            order=1,
        ),
    ]


def test_load_recursive_plan_tree(client_retort):
    # Leaf nodes without optional fields keep `None`
    assert load_plan(client_retort, json.dumps(PLAN_RESPONSE)) == [
        PlanNodeDTO(
            uid="node-1",
            type=PlanNodeType.EVENT,
            title="День первый",
            time_start=1717300000,
            time_end=1717386400,
            nodes=[
                PlanNodeDTO(
                    uid="node-1-1",
                    type=PlanNodeType.DAY,
                    title="Утро",
                    time_start=1717300000,
                    time_end=1717310000,
                    nodes=[
                        PlanNodeDTO(
                            uid="node-1-1-1",
                            type=PlanNodeType.REQUEST,
                            title="Заявка на трансфер",
                            request_id=501,
                            request_length=3,
                        ),
                    ],
                ),
                PlanNodeDTO(uid="node-1-2", type=PlanNodeType.BREAK, title="Обед"),
            ],
        ),
    ]


def test_load_topic_with_nested_sections_and_fields(client_retort):
    assert load_topic_with_fields(client_retort, TOPIC_WITH_FIELDS_RESPONSE) == TopicWithFieldsDTO(
        topic=TopicDTO(
            id=101,
            event_id=5,
            url_code="main",
            card_code="M1",
            title="Главная тема",
            order=1,
        ),
        topic_sections=[
            TopicSectionDTO(id=201, topic_id=101, title="Быт", order=1),
            TopicSectionDTO(id=202, topic_id=101, title="Программа", order=2),
        ],
        topic_fields=[
            TopicFieldDTO(id=301, section_id=201, title="Номер телефона", order=1, type=ValueType.PHONE),
            TopicFieldDTO(id=302, section_id=202, title="Фотоотчёт", order=1, type=ValueType.IMAGE),
            TopicFieldDTO(id=303, section_id=202, title="Комментарий", order=2, type=ValueType.TEXTAREA),
        ],
    )


def test_load_requests_with_camel_case_and_nulls(json_rpc_retort):
    requests = load_requests(json_rpc_retort, REQUEST_LIST_RESPONSE)
    assert requests == [
        RequestDTO(
            id=501,
            topic_id=101,
            number=12,
            status=RequestStatus.WAITING,
            update_time="2024-06-03 10:00:00",
            user_id=77,
            user_title="Иван",
            voting_number=None,
            voting_title=None,
        ),
    ]


def test_dump_requests_back_to_json(json_rpc_retort):
    requests = load_requests(json_rpc_retort, REQUEST_LIST_RESPONSE)
    dumped = json_rpc_retort.dump(requests, List[RequestDTO])
    assert dumped[0]["topicId"] == 101
    assert dumped[0]["status"] == "waiting"


def test_load_camel_case_transaction(json_rpc_retort):
    # Unknown fields of the Ethereum API are not a problem for the default policy
    assert json_rpc_retort.load(ETHEREUM_TX_RESPONSE, Transaction) == Transaction(
        block_hash="0x05f71e1b2cb4f03e547739db15d080fd30c989eda04d37ce6264c5686e0722c9",
        block_number="0x1234abcd",
        from_="0x4e3f3ce39af0bdb09f114e38a6e746f41134e882",
        chain_id="0x1",
        transaction_index="0x1a",
    )
