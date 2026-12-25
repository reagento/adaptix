from dataclasses import dataclass
from typing import Optional

import pytest
from tests_helpers.morphing import JSONSchemaOptItem, assert_morphing

from adaptix import ProviderNotFoundError, Retort, name_mapping
from adaptix._internal.morphing.facade.func import DIALECT_2020_12


class Client:
    """A class that has no loader, dumper or JSON Schema"""


@dataclass
class Event:
    id: int
    client: Optional[Client] = None


@pytest.mark.parametrize(
    "event_name_mapping",
    [
        pytest.param(name_mapping(Event, skip=["client"]), id="skip"),
        pytest.param(name_mapping(Event, only=["id"]), id="only"),
        pytest.param(name_mapping(Event, map={"client": None}), id="map_to_none"),
    ],
)
def test_skipped_field_of_unsupported_type(event_name_mapping):
    retort = Retort(recipe=[event_name_mapping])

    assert_morphing(
        retort=retort,
        tp=Event,
        data={"id": 1},
        loaded=Event(id=1),
        json_schema={
            "$schema": DIALECT_2020_12,
            "$ref": "#/$defs/Event",
            "$defs": {
                "Event": {
                    "title": "Event",
                    "type": "object",
                    "required": ["id"],
                    "properties": {"id": {"type": "integer"}},
                    "additionalProperties": JSONSchemaOptItem(input=True),
                },
            },
        },
    )
    assert retort.dump(Event(id=1, client=Client())) == {"id": 1}


def test_dumping_skipped_required_field_of_unsupported_type():
    @dataclass
    class RequiredClientEvent:
        id: int
        client: Client

    retort = Retort(recipe=[name_mapping(RequiredClientEvent, skip=["client"])])

    assert retort.dump(RequiredClientEvent(id=1, client=Client())) == {"id": 1}


def test_used_field_of_unsupported_type():
    retort = Retort()

    with pytest.raises(ProviderNotFoundError):
        retort.get_loader(Event)
    with pytest.raises(ProviderNotFoundError):
        retort.get_dumper(Event)
