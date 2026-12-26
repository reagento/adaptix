from dataclasses import dataclass

from tests_helpers import raises_exc
from tests_helpers.morphing import JSONSchemaOptItem, assert_morphing

from adaptix import Chain, P, ProviderNotFoundError, dumper, json_schema, loader
from adaptix._internal.definitions import Direction
from adaptix._internal.morphing.facade.func import DIALECT_2020_12, generate_json_schema
from adaptix._internal.morphing.json_schema.definitions import JSONSchema
from adaptix._internal.morphing.json_schema.patch import JSONSchemaPatch
from adaptix._internal.morphing.json_schema.providers import EraseJSONSchema, KeepJSONSchema
from adaptix._internal.morphing.json_schema.schema_model import JSONSchemaType


@dataclass
class Product:
    name: str
    price: float


_PRODUCT_DATA = {"name": "test", "price": 1.5}
_PRODUCT_LOADED = Product(name="test", price=1.5)


def _product_schema(*, name_prop: dict, price_prop: dict) -> dict:
    return {
        "$ref": "#/$defs/Product",
        "$schema": DIALECT_2020_12,
        "$defs": {
            "Product": {
                "title": "Product",
                "type": "object",
                "required": ["name", "price"],
                "properties": {
                    "name": name_prop,
                    "price": price_prop,
                },
                "additionalProperties": JSONSchemaOptItem(input=True),
            },
        },
    }


_DEFAULT_SCHEMA = _product_schema(name_prop={"type": "string"}, price_prop={"type": "number"})


def _product_schema_with_str_def(*, name_prop: dict, price_prop: dict, def_name: str) -> dict:
    schema = _product_schema(name_prop=name_prop, price_prop=price_prop)
    return {
        **schema,
        "$defs": {**schema["$defs"], def_name: {"type": "string"}},
    }


def test_json_schema_explicit_replaces_inferred(base_retort):
    # explicit override is applied verbatim, even though it no longer matches
    # the field's actual (str) load/dump behavior -- that mismatch is the point of this test,
    # so it can't go through assert_morphing's data round-trip + jsonschema validation.
    retort = base_retort.extend(recipe=[
        json_schema(P[Product].name, JSONSchema(type=JSONSchemaType.INTEGER)),
    ])
    schema = generate_json_schema(retort, Product, Direction.INPUT)

    assert schema["$defs"]["Product"]["properties"]["name"] == {"type": "integer"}


def test_json_schema_explicit_empty_schema(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(str, JSONSchema()),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(name_prop={}, price_prop={"type": "number"}),
    )


def test_json_schema_explicit_with_title_and_description(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(P[Product].price, JSONSchema(title="Price", description="Product price")),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(
            name_prop={"type": "string"},
            price_prop={"title": "Price", "description": "Product price"},
        ),
    )


def test_keep_json_schema_preserves_inferred_schema(base_retort):
    retort = base_retort.extend(recipe=[json_schema(str, KeepJSONSchema())])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_DEFAULT_SCHEMA,
    )


def test_erase_json_schema_on_loader_raises_error(base_retort):
    retort = base_retort.extend(recipe=[
        loader(str, lambda x: x, json_schema=EraseJSONSchema()),
    ])

    raises_exc(
        ProviderNotFoundError(
            f"Cannot produce JSONSchema for type {Product}",
            "  × Cannot create JSON Schema for model. JSON Schemas for some fields cannot be created\n"
            "  │ Location: ‹Product›\n"
            "  ╰──▷ JSON Schema is erased\n"
            "       Location: ‹Product.name: str›",
        ),
        lambda: generate_json_schema(retort, Product, Direction.INPUT),
    )


def test_erase_json_schema_on_dumper_raises_error(base_retort):
    retort = base_retort.extend(recipe=[
        dumper(str, lambda x: x, json_schema=EraseJSONSchema()),
    ])

    raises_exc(
        ProviderNotFoundError(
            f"Cannot produce JSONSchema for type {Product}",
            "  × \n"
            "  │ Location: ‹Product›\n"
            "  ╰──▷ JSON Schema is erased\n"
            "       Location: ‹Product.name: str›",
        ),
        lambda: generate_json_schema(retort, Product, Direction.OUTPUT),
    )


def test_patch_merge_with_adds_description(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(
            P[Product].name,
            JSONSchemaPatch().merge_with(JSONSchema(description="The product name"), Chain.LAST),
        ),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(
            name_prop={"description": "The product name", "type": "string"},
            price_prop={"type": "number"},
        ),
    )


def test_patch_merge_with_chain_first_overrides_inferred(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(
            P[Product].price,
            JSONSchemaPatch().merge_with(JSONSchema(type=JSONSchemaType.STRING), Chain.FIRST),
        ),
    ])
    schema = generate_json_schema(retort, Product, Direction.INPUT)

    assert schema["$defs"]["Product"]["properties"]["price"] == {"type": "string"}


def test_patch_merge_with_chain_last_base_wins_over_conflicting_override(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(
            P[Product].name,
            JSONSchemaPatch().merge_with(JSONSchema(type=JSONSchemaType.INTEGER), Chain.LAST),
        ),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(
            name_prop={"type": "string"},
            price_prop={"type": "number"},
        ),
    )


def test_patch_replace_title(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(
            P[Product].name,
            JSONSchemaPatch().replace("title", lambda _: "CustomTitle"),
        ),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(
            name_prop={"title": "CustomTitle", "type": "string"},
            price_prop={"type": "number"},
        ),
    )


def test_json_schema_inline_embeds_directly(base_retort):
    retort = base_retort.extend(recipe=[json_schema(str, inline=True)])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_DEFAULT_SCHEMA,
    )


def test_json_schema_not_inline_uses_ref(base_retort):
    retort = base_retort.extend(recipe=[json_schema(str, inline=False)])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema_with_str_def(
            name_prop={"$ref": "#/$defs/str"},
            price_prop={"type": "number"},
            def_name="str",
        ),
    )


def test_json_schema_pinned_ref(base_retort):
    retort = base_retort.extend(recipe=[json_schema(str, ref="MyString", inline=False)])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema_with_str_def(
            name_prop={"$ref": "#/$defs/MyString"},
            price_prop={"type": "number"},
            def_name="MyString",
        ),
    )


def test_loader_custom_json_schema_kwarg_reflected_in_schema(base_retort):
    retort = base_retort.extend(recipe=[
        loader(str, str, json_schema=JSONSchema(type=JSONSchemaType.STRING, title="CustomStr")),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(
            name_prop={"title": "CustomStr", "type": "string"},
            price_prop={"type": "number"},
        ),
    )


def test_multiple_overrides_on_different_fields(base_retort):
    retort = base_retort.extend(recipe=[
        json_schema(P[Product].name, JSONSchema(title="Name")),
        json_schema(P[Product].price, JSONSchema(title="Price")),
    ])

    assert_morphing(
        retort=retort,
        tp=Product,
        data=_PRODUCT_DATA,
        loaded=_PRODUCT_LOADED,
        json_schema=_product_schema(
            name_prop={"title": "Name"},
            price_prop={"title": "Price"},
        ),
    )
