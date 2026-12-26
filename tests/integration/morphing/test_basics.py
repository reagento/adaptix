from dataclasses import dataclass
from typing import Any, TypedDict

from tests_helpers import raises_exc, requires, with_trail
from tests_helpers.morphing import JSONSchemaOptItem, assert_load_error, assert_morphing, json_schema_error

from adaptix import DebugTrail, loader as loader_recipe
from adaptix._internal.feature_requirement import HAS_PY_315
from adaptix._internal.morphing.json_schema.schema_model import JSONSchemaType
from adaptix.load_error import AggregateLoadError, TypeLoadError


def test_any(base_retort):
    @dataclass
    class ExampleAny:
        field1: Any
        field2: Any

    retort = base_retort

    loader = retort.get_loader(ExampleAny)
    assert loader({"field1": 1, "field2": 1}) == ExampleAny(field1=1, field2=1)

    dumper = retort.get_dumper(ExampleAny)
    assert dumper(ExampleAny(field1=1, field2=1)) == {"field1": 1, "field2": 1}


def test_object(base_retort):
    @dataclass
    class ExampleObject:
        field1: object
        field2: object

    retort = base_retort

    loader = retort.get_loader(ExampleObject)
    assert loader({"field1": 1, "field2": 1}) == ExampleObject(field1=1, field2=1)

    dumper = retort.get_dumper(ExampleObject)
    assert dumper(ExampleObject(field1=1, field2=1)) == {"field1": 1, "field2": 1}


@dataclass
class ExampleInt:
    field1: int
    field2: int


def test_int(base_retort, strict_coercion, debug_trail):
    retort = base_retort

    assert_morphing(
        retort=retort,
        tp=ExampleInt,
        data={"field1": 1, "field2": 1},
        loaded=ExampleInt(field1=1, field2=1),
        dumped={"field1": 1, "field2": 1},
        json_schema={
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$defs": {
                "ExampleInt": {
                    "additionalProperties": JSONSchemaOptItem(input=True),
                    "properties": {
                        "field1": {"type": "integer"},
                        "field2": {"type": "integer"},
                    },
                    "required": ["field1", "field2"],
                    "type": "object",
                    "title": "ExampleInt",
                },
            },
            "$ref": "#/$defs/ExampleInt",
        },
    )

    if not strict_coercion:
        # lax coercion loads "1" as 1
        assert retort.load({"field1": 1, "field2": "1"}, ExampleInt) == ExampleInt(field1=1, field2=1)
    else:
        if debug_trail == DebugTrail.ALL:
            assert_load_error(
                retort=retort,
                tp=ExampleInt,
                data={"field1": 1, "field2": "1"},
                exc=AggregateLoadError(
                    f"while loading model {ExampleInt}",
                    [
                        with_trail(
                            TypeLoadError(int, "1"),
                            ["field2"],
                        ),
                    ],
                ),
                json_schema_errors=[
                    json_schema_error.at("field2").type(expected=JSONSchemaType.INTEGER),
                ],
            )
        elif debug_trail == DebugTrail.DISABLE:
            # strict coercion with disabled debug trail raises the error directly
            raises_exc(
                TypeLoadError(int, "1"),
                lambda: retort.load({"field1": 1, "field2": "1"}, ExampleInt),
            )
        else:
            # strict coercion with first error trail keeps the trail on the error
            raises_exc(
                with_trail(TypeLoadError(int, "1"), ["field2"]),
                lambda: retort.load({"field1": 1, "field2": "1"}, ExampleInt),
            )


def test_int_child(base_retort):
    class CustomInt(int):
        pass

    default = CustomInt(0)

    @dataclass
    class Model:
        field1: CustomInt = default

    retort = base_retort.extend(recipe=[loader_recipe(CustomInt, CustomInt)])
    assert retort.load({}, Model).field1 is default


@requires(HAS_PY_315)
def test_typed_dict_extra_items(base_retort):
    class Model(TypedDict, extra_items=int):
        value: str

    retort = base_retort
    data = {"value": "abc", "extra": 1}
    assert retort.load(data, Model) == {"value": "abc"}
    assert retort.dump(data, Model) == {"value": "abc"}
