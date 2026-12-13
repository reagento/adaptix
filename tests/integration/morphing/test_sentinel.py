from dataclasses import dataclass
from datetime import date
from typing import Optional

import pytest
from tests_helpers import requires

from adaptix import P, ProviderNotFoundError, Retort, as_sentinel, name_mapping
from adaptix._internal.feature_requirement import HAS_PY_315
from adaptix.json_schema import Direction, generate_json_schema


def test_loader_with_sentinel_builtin(debug_trail):
    @dataclass
    class Model:
        value: int
        optional_value: Optional[int] = 7

    loader = Retort(debug_trail=debug_trail).get_loader(Model)

    assert loader({"value": 1}) == Model(1)
    assert loader({"value": 1, "optional_value": None}) == Model(1, None)


@requires(HAS_PY_315)
def test_sentinel_field(debug_trail):
    MISSING = sentinel("MISSING")

    @dataclass
    class Model:
        value: date | None | MISSING = MISSING

    retort = Retort(debug_trail=debug_trail, recipe=[name_mapping(omit_default=True)])
    assert retort.load({}, Model).value is MISSING
    assert retort.dump(Model()) == {}
    assert retort.load({"value": None}, Model).value is None
    assert retort.dump(Model(None)) == {"value": None}
    assert retort.load({"value": "2025-01-02"}, Model).value == date(2025, 1, 2)
    assert retort.dump(Model(date(2025, 1, 2))) == {"value": "2025-01-02"}


def test_field_schema_respects_scoped_sentinel():
    @dataclass
    class Model:
        missing: date | None = None
        nullable: date | None = None

    retort = Retort(recipe=[as_sentinel(P[Model].missing[None])])
    for direction in Direction:
        schema = generate_json_schema(retort, Model, direction)
        [model_schema] = schema["$defs"].values()
        properties = model_schema["properties"]
        assert "default" not in properties["missing"]
        assert properties["nullable"]["default"] is None


@requires(HAS_PY_315)
def test_sentinel_provider():
    first = sentinel("FIRST")
    second = sentinel("SECOND")
    retort = Retort()
    for get_processor in (retort.get_loader, retort.get_dumper):
        with pytest.raises(ProviderNotFoundError, match="Sentinels are not meant to be represented externally"):
            get_processor(first)
        with pytest.raises(ProviderNotFoundError, match="union consisting only of sentinels"):
            get_processor(first | second)

    for direction in Direction:
        schema = generate_json_schema(retort, first | str | second, direction)
        assert schema["anyOf"] == [{"type": "string"}]
