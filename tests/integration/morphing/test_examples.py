from dataclasses import dataclass

from tests_helpers.morphing import JSONSchemaFork, JSONSchemaOptItem, assert_morphing


@dataclass
class Book:
    title: str
    price: int
    author: str = "Unknown author"


def test_readme(base_retort):
    retort = base_retort

    assert_morphing(
        retort=retort,
        tp=Book,
        data={"title": "Fahrenheit 451", "price": 100},
        loaded=Book(title="Fahrenheit 451", price=100),
        dumped={"title": "Fahrenheit 451", "price": 100, "author": "Unknown author"},
        json_schema={
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$defs": {
                "Book": {
                    "additionalProperties": JSONSchemaOptItem(input=True),
                    "properties": {
                        "author": {"type": "string", "default": "Unknown author"},
                        "price": {"type": "integer"},
                        "title": {"type": "string"},
                    },
                    "required": JSONSchemaFork(
                        input=["title", "price"],
                        output=["title", "price", "author"],
                    ),
                    "type": "object",
                    "title": "Book",
                },
            },
            "$ref": "#/$defs/Book",
        },
    )
