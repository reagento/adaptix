# source: https://github.com/morrs1/EducationPlatform
# Online testing platform with an event-driven answer service.
# Domain events are serialized into an outbox using adaptix `dumper` recipes.
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from adaptix import Retort, dumper
from adaptix.conversion import coercer, get_converter

# Retort that converts `UUID` to string and `datetime` to ISO format.
# In the original project it also feeds an outbox message serialization.
event_retort = Retort(
    recipe=[
        dumper(UUID, str),
        dumper(datetime, lambda dt: dt.isoformat()),
    ],
)


@dataclass(frozen=True)
class Event:
    event_id: Optional[UUID]
    event_date: Optional[datetime]

    @property
    def event_type(self) -> str:
        return self.__class__.__name__


@dataclass(frozen=True)
class QuestionAsked(Event):
    question_id: UUID
    test_id: UUID
    asker_id: UUID


@dataclass(frozen=True)
class AnswerChecked(Event):
    answer_id: UUID
    question_id: UUID
    checker_id: UUID
    is_correct: bool
    score: float


def serialize_event(event: Event) -> str:
    # Just like the real serializer: dump to dict and turn into JSON
    return json.dumps(event_retort.dump(event))


QUESTION_ASKED = QuestionAsked(
    event_id=UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8"),
    event_date=datetime(2024, 5, 17, 12, 30, 45, tzinfo=timezone.utc),
    question_id=UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8"),
    test_id=UUID("6ba7b812-9dad-11d1-80b4-00c04fd430c8"),
    asker_id=UUID("6ba7b813-9dad-11d1-80b4-00c04fd430c8"),
)

ANSWER_CHECKED = AnswerChecked(
    event_id=UUID("7ba7b810-9dad-11d1-80b4-00c04fd430c8"),
    event_date=datetime(2024, 5, 17, 12, 35, tzinfo=timezone.utc),
    answer_id=UUID("7ba7b811-9dad-11d1-80b4-00c04fd430c8"),
    question_id=UUID("7ba7b812-9dad-11d1-80b4-00c04fd430c8"),
    checker_id=UUID("7ba7b813-9dad-11d1-80b4-00c04fd430c8"),
    is_correct=True,
    score=4.5,
)


def test_dump_question_asked():
    assert event_retort.dump(QUESTION_ASKED) == {
        "event_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
        "event_date": "2024-05-17T12:30:45+00:00",
        "question_id": "6ba7b811-9dad-11d1-80b4-00c04fd430c8",
        "test_id": "6ba7b812-9dad-11d1-80b4-00c04fd430c8",
        "asker_id": "6ba7b813-9dad-11d1-80b4-00c04fd430c8",
    }


def test_dump_answer_checked():
    assert event_retort.dump(ANSWER_CHECKED) == {
        "event_id": "7ba7b810-9dad-11d1-80b4-00c04fd430c8",
        "event_date": "2024-05-17T12:35:00+00:00",
        "answer_id": "7ba7b811-9dad-11d1-80b4-00c04fd430c8",
        "question_id": "7ba7b812-9dad-11d1-80b4-00c04fd430c8",
        "checker_id": "7ba7b813-9dad-11d1-80b4-00c04fd430c8",
        "is_correct": True,
        "score": 4.5,
    }


def test_serialize_to_json_outbox_payload():
    payload = json.loads(serialize_event(QUESTION_ASKED))
    assert payload["event_id"] == "6ba7b810-9dad-11d1-80b4-00c04fd430c8"
    assert payload["event_date"] == "2024-05-17T12:30:45+00:00"


def test_dumped_events_are_json_serializable():
    # The whole point of the outbox: everything must end up in a JSON column
    for event in (QUESTION_ASKED, ANSWER_CHECKED):
        assert isinstance(json.dumps(event_retort.dump(event)), str)


# Vector search results come from Chroma, where every field is a plain value,
# and are mapped into a frozen domain model with `get_converter` + `coercer`.
@dataclass(frozen=True, slots=True)
class RawSearchResult:
    chunk_id: str  # raw string from document metadata
    content: str
    score: float


@dataclass(frozen=True, slots=True)
class VectorSearchResult:
    chunk_id: UUID
    content: str
    score: float


_to_domain = get_converter(
    RawSearchResult,
    VectorSearchResult,
    recipe=[
        coercer(str, UUID, UUID),  # chunk_id: str -> UUID
    ],
)


def test_raw_vector_search_result_is_converted_into_domain_model():
    domain = _to_domain(RawSearchResult(chunk_id="7ba7b810-9dad-11d1-80b4-00c04fd430c8", content="chunk", score=0.75))
    assert domain == VectorSearchResult(
        chunk_id=UUID("7ba7b810-9dad-11d1-80b4-00c04fd430c8"),
        content="chunk",
        score=0.75,
    )
    # Only the annotated `str -> UUID` pair is coerced, everything else is matched by name
    assert domain.chunk_id == UUID("7ba7b810-9dad-11d1-80b4-00c04fd430c8")
