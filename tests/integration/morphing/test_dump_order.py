from dataclasses import dataclass

from adaptix import name_mapping


def test_simple(base_retort):
    @dataclass
    class Example:
        c: int
        a: int
        b: int

    retort = base_retort

    dumper = retort.get_dumper(Example)
    assert list(dumper(Example(c=1, a=2, b=3)).items()) == [("c", 1), ("a", 2), ("b", 3)]


def test_name_flattening(base_retort):
    @dataclass
    class Example:
        c: int
        a: int
        e: int
        b: int

    retort = base_retort.extend(
        recipe=[
            name_mapping(Example, map={"e": ("q", "e")}),
        ],
    )

    dumper = retort.get_dumper(Example)
    assert list(dumper(Example(c=1, a=2, e=3, b=4)).items()) == [("c", 1), ("a", 2), ("b", 4), ("q", {"e": 3})]
