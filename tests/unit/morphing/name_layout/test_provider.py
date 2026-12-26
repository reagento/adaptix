from dataclasses import dataclass
from types import FunctionType
from typing import Any, Dict, Optional, Union

import pytest
from dirty_equals import IsInstance
from tests_helpers.pytest_tools import raises_exc_text

from adaptix import NameStyle, Provider, Retort, name_mapping
from adaptix._internal.model_tools.definitions import (
    BaseField,
    BaseShape,
    Default,
    DefaultFactory,
    DefaultValue,
    InputField,
    InputShape,
    NoDefault,
    OutputField,
    OutputShape,
    Param,
    ParamKind,
    ParamKwargs,
    create_attr_accessor,
)
from adaptix._internal.morphing.model.crown_definitions import (
    ExtraCollect,
    ExtraExtract,
    ExtraForbid,
    ExtraKwargs,
    ExtraSaturate,
    ExtraSkip,
    ExtraTargets,
    InpDictCrown,
    InpFieldCrown,
    InpListCrown,
    InpNoneCrown,
    InputNameLayout,
    InputNameLayoutRequest,
    OutDictCrown,
    OutFieldCrown,
    OutListCrown,
    OutNoneCrown,
    OutputNameLayout,
    OutputNameLayoutRequest,
)
from adaptix._internal.morphing.request_cls import DumperRequest, LoaderRequest
from adaptix._internal.provider.loc_stack_filtering import LocStack, P
from adaptix._internal.provider.location import TypeHintLoc
from adaptix._internal.provider.shape_provider import InputShapeRequest, OutputShapeRequest
from adaptix._internal.provider.value_provider import ValueProvider


@dataclass
class TestField:
    id: str
    is_required: bool = True
    default: Default = NoDefault()


@dataclass
class Layouts:
    inp: InputNameLayout
    out: OutputNameLayout


def stub(*args, **kwargs):
    pass


@dataclass
class Stub:
    pass


def make_layouts(
    base_retort: Retort,
    *fields_or_providers: Union[TestField, Provider],
) -> Layouts:
    fields = [element for element in fields_or_providers if isinstance(element, TestField)]
    providers = [element for element in fields_or_providers if isinstance(element, Provider)]
    input_shape = InputShape(
        fields=tuple(
            InputField(
                id=fld.id,
                type=Any,
                default=fld.default,
                metadata={},
                is_required=fld.is_required,
                original=None,
            )
            for fld in fields
        ),
        params=tuple(
            Param(
                field_id=fld.id,
                name=fld.id,
                kind=ParamKind.POS_OR_KW,
            )
            for fld in fields
        ),
        constructor=stub,
        kwargs=ParamKwargs(Any),
        overridden_types=frozenset(fld.id for fld in fields),
    )
    output_shape = OutputShape(
        fields=tuple(
            OutputField(
                id=fld.id,
                type=Any,
                default=fld.default,
                metadata={},
                accessor=create_attr_accessor(
                    attr_name=fld.id,
                    is_required=fld.is_required,
                ),
                original=None,
            )
            for fld in fields
        ),
        overridden_types=frozenset(fld.id for fld in fields),
    )
    retort = base_retort.extend(
        recipe=[
            *providers,
            ValueProvider(InputShapeRequest, input_shape),
            ValueProvider(OutputShapeRequest, output_shape),
        ],
    )
    retort.get_loader(Stub)
    retort.get_dumper(Stub)
    loc = TypeHintLoc(
        type=Stub,
    )
    inp_request = InputNameLayoutRequest(
        loc_stack=LocStack(loc),
        shape=input_shape,
    )
    out_request = OutputNameLayoutRequest(
        loc_stack=LocStack(loc),
        shape=output_shape,
    )

    cannot_provide_text = "cannot provide {}"
    inp_name_layout = retort._facade_provide(inp_request, error_message=cannot_provide_text.format(inp_request))
    out_name_layout = retort._facade_provide(out_request, error_message=cannot_provide_text.format(out_request))

    loader_request = LoaderRequest(loc_stack=LocStack(loc))
    retort._facade_provide(loader_request, error_message=cannot_provide_text.format(loader_request))

    dumper_request = DumperRequest(loc_stack=LocStack(loc))
    retort._facade_provide(dumper_request, error_message=cannot_provide_text.format(dumper_request))
    return Layouts(inp_name_layout, out_name_layout)


DEFAULT_NAME_MAPPING = name_mapping(
    chain=None,
    skip=(),
    only=P.ANY,
    map={},
    trim_trailing_underscore=True,
    name_style=None,
    as_list=False,
    omit_default=False,
    extra_in=ExtraSkip(),
    extra_out=ExtraSkip(),
)


def test_default_parameters(base_retort):
    layouts = make_layouts(
        base_retort,
        TestField("a"),
        TestField("b_"),
        TestField("c_", default=DefaultValue(0)),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpDictCrown(
                map={
                    "a": InpFieldCrown("a"),
                    "b": InpFieldCrown("b_"),
                    "c": InpFieldCrown("c_"),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "a": OutFieldCrown("a"),
                    "b": OutFieldCrown("b_"),
                    "c": OutFieldCrown("c_"),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def assert_flat_name_mapping(
    base_retort: Retort,
    provider: Provider,
    mapping: Dict[str, Optional[str]],
):
    layouts = make_layouts(
        base_retort,
        *[
            TestField(field_name, is_required=False)
            for field_name in mapping
        ],
        provider,
        DEFAULT_NAME_MAPPING,
    )
    assert {
        crown.id: key
        for key, crown in layouts.inp.crown.map.items()
    } == {
        key: mapped_key
        for key, mapped_key in mapping.items()
        if mapped_key is not None
    }


def test_name_mutating(base_retort):
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            map={},
            trim_trailing_underscore=True,
            name_style=NameStyle.UPPER,
        ),
        {
            "a": "A",
            "b": "B",
            "c_": "C",
            "d__": "D__",
        },
    )
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            map={},
            trim_trailing_underscore=False,
            name_style=NameStyle.UPPER,
        ),
        {
            "a": "A",
            "b": "B",
            "c_": "C_",
            "d__": "D__",
        },
    )
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            map={"a": "z"},
            trim_trailing_underscore=True,
            name_style=NameStyle.UPPER,
        ),
        {
            "a": "z",
            "b": "B",
            "c_": "C",
            "d__": "D__",
        },
    )
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            map={"a": "z", "c_": "y"},
            trim_trailing_underscore=True,
            name_style=NameStyle.UPPER,
        ),
        {
            "a": "z",
            "b": "B",
            "c_": "y",
            "d__": "D__",
        },
    )


def test_name_filtering(base_retort):
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            skip=["a", "xxx"],
            only=P.ANY,
            map={},
        ),
        {
            "a": None,
            "b": "b",
            "c": "c",
        },
    )
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            skip=[],
            only=["a"],
            map={},
        ),
        {
            "a": "a",
            "b": None,
            "c": None,
        },
    )
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            skip=["b"],
            only=P.ANY,
            map={},
        ),
        {
            "a": "a",
            "b": None,
            "c": "c",
        },
    )
    assert_flat_name_mapping(
        base_retort,
        name_mapping(
            skip=["b"],
            only=["a", "b"],
            map={},
        ),
        {
            "a": "a",
            "b": None,
            "c": None,
        },
    )


def test_as_list(base_retort):
    assert make_layouts(
        base_retort,
        TestField("a"),
        TestField("b"),
        name_mapping(
            map={},
            as_list=True,
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpListCrown(
                map=(
                    InpFieldCrown(id="a"),
                    InpFieldCrown(id="b"),
                ),
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutListCrown(
                map=(
                    OutFieldCrown(id="a"),
                    OutFieldCrown(id="b"),
                ),
            ),
            extra_move=None,
        ),
    )

    assert make_layouts(
        base_retort,
        TestField("a"),
        TestField("b"),
        TestField("c"),
        name_mapping(
            map={
                "a": 1,
                "b": 0,
            },
            as_list=True,
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpListCrown(
                map=(
                    InpFieldCrown(id="b"),
                    InpFieldCrown(id="a"),
                    InpFieldCrown(id="c"),
                ),
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutListCrown(
                map=(
                    OutFieldCrown(id="b"),
                    OutFieldCrown(id="a"),
                    OutFieldCrown(id="c"),
                ),
            ),
            extra_move=None,
        ),
    )


def test_map_via_pred(base_retort):
    assert make_layouts(
        base_retort,
        TestField("a"),
        TestField("b"),
        TestField("c"),
        name_mapping(
            map=[
                ("a|b", ("foo", ...)),
            ],
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpDictCrown(
                map={
                    "foo": InpDictCrown(
                        map={
                            "a": InpFieldCrown("a"),
                            "b": InpFieldCrown("b"),
                        },
                        extra_policy=ExtraSkip(),
                    ),
                    "c": InpFieldCrown("c"),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "foo": OutDictCrown(
                        map={
                            "a": OutFieldCrown("a"),
                            "b": OutFieldCrown("b"),
                        },
                        sieves={},
                    ),
                    "c": OutFieldCrown("c"),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def my_func_mapper(shape: BaseShape, field: BaseField):
    return "$" + field.id


def test_map_via_func(base_retort):
    assert make_layouts(
        base_retort,
        TestField("a"),
        TestField("b"),
        TestField("c"),
        name_mapping(
            map=[
                ("a|b", my_func_mapper),
            ],
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpDictCrown(
                map={
                    "$a": InpFieldCrown("a"),
                    "$b": InpFieldCrown("b"),
                    "c": InpFieldCrown("c"),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "$a": OutFieldCrown("a"),
                    "$b": OutFieldCrown("b"),
                    "c": OutFieldCrown("c"),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_map_to_none(base_retort):
    assert make_layouts(
        base_retort,
        TestField("a", is_required=False),
        TestField("b", is_required=False),
        TestField("c", is_required=False),
        name_mapping(
            map={
                "b": None,
            },
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpDictCrown(
                map={
                    "a": InpFieldCrown("a"),
                    "c": InpFieldCrown("c"),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "a": OutFieldCrown("a"),
                    "c": OutFieldCrown("c"),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_gaps_filling(base_retort):
    assert make_layouts(
        base_retort,
        TestField("a"),
        TestField("b"),
        name_mapping(
            map={
                "a": 0,
                "b": 2,
            },
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpListCrown(
                map=(
                    InpFieldCrown(id="a"),
                    InpNoneCrown(),
                    InpFieldCrown(id="b"),
                ),
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutListCrown(
                map=(
                    OutFieldCrown(id="a"),
                    OutNoneCrown(placeholder=DefaultValue(value=None)),
                    OutFieldCrown(id="b"),
                ),
            ),
            extra_move=None,
        ),
    )


def test_structure_flattening(base_retort):
    assert make_layouts(
        base_retort,
        TestField("a"),
        TestField("b"),
        TestField("c"),
        TestField("d"),
        TestField("e"),
        TestField("f"),
        name_mapping(
            map={
                "a": ("x", "y", 0),
                "b": ("x", "y", 1),
                "c": ("x", "z"),
                "d": ("w", 0),
                "e": ("x", ...),
            },
        ),
        DEFAULT_NAME_MAPPING,
    ) == Layouts(
        inp=InputNameLayout(
            crown=InpDictCrown(
                map={
                    "f": InpFieldCrown(id="f"),
                    "w": InpListCrown(
                        map=(
                            InpFieldCrown(id="d"),
                        ),
                        extra_policy=ExtraSkip(),
                    ),
                    "x": InpDictCrown(
                        map={
                            "e": InpFieldCrown(id="e"),
                            "y": InpListCrown(
                                map=(
                                    InpFieldCrown(id="a"),
                                    InpFieldCrown(id="b"),
                                ),
                                extra_policy=ExtraSkip(),
                            ),
                            "z": InpFieldCrown(id="c"),
                        },
                        extra_policy=ExtraSkip(),
                    ),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        out=OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "f": OutFieldCrown(id="f"),
                    "w": OutListCrown(
                        map=(
                            OutFieldCrown(id="d"),
                        ),
                    ),
                    "x": OutDictCrown(
                        map={
                            "e": OutFieldCrown(id="e"),
                            "y": OutListCrown(
                                map=(
                                    OutFieldCrown(id="a"),
                                    OutFieldCrown(id="b"),
                                ),
                            ),
                            "z": OutFieldCrown(id="c"),
                        },
                        sieves={},
                    ),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_omit_default(base_retort):
    layouts = make_layouts(
        base_retort,
        TestField("a_", default=NoDefault()),
        TestField("b_", default=DefaultValue(0)),
        TestField("c_", default=DefaultFactory(list)),
        name_mapping(omit_default=True),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        IsInstance(InputNameLayout),
        OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "a": OutFieldCrown("a_"),
                    "b": OutFieldCrown("b_"),
                    "c": OutFieldCrown("c_"),
                },
                sieves={
                    "b": IsInstance(FunctionType),
                    "c": IsInstance(FunctionType),
                },
            ),
            extra_move=None,
        ),
    )

    layouts = make_layouts(
        base_retort,
        TestField("a_", default=NoDefault()),
        TestField("b_", default=DefaultValue(0)),
        TestField("c_", default=DefaultFactory(list)),
        name_mapping(
            omit_default=False,
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        IsInstance(InputNameLayout),
        OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "a": OutFieldCrown("a_"),
                    "b": OutFieldCrown("b_"),
                    "c": OutFieldCrown("c_"),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def my_saturator(obj, extra):
    pass


@pytest.mark.parametrize(
    ["extra_in", "extra_policy", "extra_move"],
    [
        (
            ExtraSkip(),
            ExtraSkip(),
            None,
        ),
        (
            ExtraForbid(),
            ExtraForbid(),
            None,
        ),
        (
            ExtraKwargs(),
            ExtraCollect(),
            ExtraKwargs(),
        ),
        (
            "a",
            ExtraCollect(),
            ExtraTargets(("a",)),
        ),
        (
            ["a"],
            ExtraCollect(),
            ExtraTargets(("a",)),
        ),
        (
            ("a",),
            ExtraCollect(),
            ExtraTargets(("a",)),
        ),
        (
            {"a"},
            ExtraCollect(),
            ExtraTargets(("a",)),
        ),
        (
            my_saturator,
            ExtraCollect(),
            ExtraSaturate(my_saturator),
        ),
    ],
)
def test_input_extra_dict(base_retort, extra_in, extra_policy, extra_move):
    layouts = make_layouts(
        base_retort,
        TestField("a"),
        name_mapping(
            extra_in=extra_in,
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpDictCrown(
                map={} if isinstance(extra_move, ExtraTargets) else {"a": InpFieldCrown("a")},
                extra_policy=extra_policy,
            ),
            extra_move=extra_move,
        ),
        IsInstance(OutputNameLayout),
    )


def my_extractor(obj):
    pass


@pytest.mark.parametrize(
    ["extra_out", "extra_move"],
    [
        (
            ExtraSkip(),
            None,
        ),
        (
            "a",
            ExtraTargets(("a",)),
        ),
        (
            ["a"],
            ExtraTargets(("a",)),
        ),
        (
            ("a",),
            ExtraTargets(("a",)),
        ),
        (
            {"a"},
            ExtraTargets(("a",)),
        ),
        (
            my_extractor,
            ExtraExtract(my_extractor),
        ),
    ],
)
def test_output_extra_dict(base_retort, extra_out, extra_move):
    layouts = make_layouts(
        base_retort,
        TestField("a"),
        name_mapping(
            extra_out=extra_out,
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        IsInstance(InputNameLayout),
        OutputNameLayout(
            crown=OutDictCrown(
                map={} if isinstance(extra_move, ExtraTargets) else {"a": OutFieldCrown("a")},
                sieves={},
            ),
            extra_move=extra_move,
        ),
    )


def test_extra_at_list(base_retort):
    layouts = make_layouts(
        base_retort,
        TestField("a"),
        name_mapping(
            map={
                "a": 0,
            },
            extra_in=ExtraSkip(),
            extra_out=ExtraSkip(),
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpListCrown(
                map=(
                    InpFieldCrown("a"),
                ),
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutListCrown(
                map=(
                    OutFieldCrown("a"),
                ),
            ),
            extra_move=None,
        ),
    )

    layouts = make_layouts(
        base_retort,
        TestField("a"),
        name_mapping(
            map={
                "a": 0,
            },
            extra_in=ExtraForbid(),
            extra_out=ExtraSkip(),
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpListCrown(
                map=(
                    InpFieldCrown("a"),
                ),
                extra_policy=ExtraForbid(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutListCrown(
                map=(
                    OutFieldCrown("a"),
                ),
            ),
            extra_move=None,
        ),
    )

    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a"),
            TestField("b"),
            name_mapping(
                map={
                    "a": 0,
                },
                extra_in="b",
                extra_out="b",
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class '__main__.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Cannot use collecting extra_in='b' with mapping to list
        """,
        {
            "Stub": Stub.__qualname__,
            "__main__": __name__,
        },
    )


def test_required_field_skip(base_retort):
    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a", is_required=True),
            TestField("b", is_required=True),
            name_mapping(
                skip=["a"],
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class 'tests.unit.morphing.name_layout.test_provider.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Required fields ['a'] are skipped
        """,
        {
            "Stub": Stub.__qualname__,
        },
    )


def test_inconsistent_path_elements(base_retort):
    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a", is_required=True),
            TestField("b", is_required=True),
            name_mapping(
                map={
                    "a": ("x", "y"),
                    "b": ("x", 0),
                },
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class 'tests.unit.morphing.name_layout.test_provider.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Inconsistent path elements at ('x',) — got string (e.g. 'y') and integer (e.g. 0) keys
        """,
        {
            "Stub": Stub.__qualname__,
        },
    )


def test_duplicated_path_one_group(base_retort):
    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a"),
            TestField("b"),
            name_mapping(
                map={
                    "a": "x",
                    "b": "x",
                },
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class 'tests.unit.morphing.name_layout.test_provider.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Some fields point to the same path (have same alias)
             ╰──▷ Fields ['a', 'b'] point to the ('x',)
        """,
        {
            "Stub": Stub.__qualname__,
        },
    )


def test_duplicated_path_three_groups(base_retort):
    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a"),
            TestField("b"),
            TestField("c"),
            TestField("d"),
            TestField("e"),
            TestField("f"),
            name_mapping(
                map={
                    "a": "x",
                    "b": "x",
                    "c": "y",
                    "d": "y",
                    "e": "z",
                    "f": "z",
                },
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class 'tests.unit.morphing.name_layout.test_provider.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Some fields point to the same path (have same alias)
             ├──▷ Fields ['a', 'b'] point to the ('x',)
             ├──▷ Fields ['c', 'd'] point to the ('y',)
             ╰──▷ Fields ['e', 'f'] point to the ('z',)
        """,
        {
            "Stub": Stub.__qualname__,
        },
    )


def test_optional_field_at_list(base_retort):
    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a", is_required=True),
            TestField("b", is_required=False),
            name_mapping(
                map={
                    "a": 0,
                    "b": 1,
                },
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class 'tests.unit.morphing.name_layout.test_provider.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Optional fields cannot be mapped to list elements
             ╰──▷ Field 'b' points to (1,)
        """,
        {
            "Stub": Stub.__qualname__,
        },
    )


def test_one_path_is_prefix_of_another(base_retort):
    raises_exc_text(
        lambda: make_layouts(
        base_retort,
            TestField("a", is_required=True),
            TestField("b", is_required=True),
            TestField("c", is_required=True),
            name_mapping(
                map={
                    "a": 0,
                    "b": (0, "b"),
                    "c": (0, "c"),
                },
            ),
            DEFAULT_NAME_MAPPING,
        ),
        """
        adaptix.ProviderNotFoundError: Cannot produce loader for type <class 'tests.unit.morphing.name_layout.test_provider.Stub'>
          × Cannot create loader for model. Cannot fetch `InputNameLayout`
          │ Location: ‹Stub›
          ╰──▷ Path to the field must not be a prefix of another path
             ╰──▷ Field 'a' points to path (0,) which is prefix of:
                ├──▷ Field 'b' points to (0, 'b')
                ╰──▷ Field 'c' points to (0, 'c')
        """,
        {
            "Stub": Stub.__qualname__,
        },
    )


def test_chaining_priority(base_retort):
    layouts = make_layouts(
        base_retort,
        TestField("a"),
        name_mapping(
            map={
                "a": "x",
            },
        ),
        name_mapping(
            map={
                "a": "y",
            },
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpDictCrown(
                map={"x": InpFieldCrown("a")},
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutDictCrown(
                map={"x": OutFieldCrown("a")},
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_ellipsis_replacing_str_key(base_retort):
    layouts = make_layouts(
        base_retort,
        TestField("a_"),
        TestField("b"),
        name_mapping(
            name_style=NameStyle.UPPER,
            map=[
                (".*", ("data", ...)),
            ],
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpDictCrown(
                map={
                    "data": InpDictCrown(
                        map={
                            "A": InpFieldCrown("a_"),
                            "B": InpFieldCrown("b"),
                        },
                        extra_policy=ExtraSkip(),
                    ),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "data": OutDictCrown(
                        map={
                            "A": OutFieldCrown("a_"),
                            "B": OutFieldCrown("b"),
                        },
                        sieves={},
                    ),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_ellipsis_replacing_int_key(base_retort):
    layouts = make_layouts(
        base_retort,
        TestField("a_"),
        TestField("b"),
        name_mapping(
            as_list=True,
            map=(
                (".*", ("data", ...)),
            ),
        ),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpDictCrown(
                map={
                    "data": InpListCrown(
                        map=(
                            InpFieldCrown("a_"),
                            InpFieldCrown("b"),
                        ),
                        extra_policy=ExtraSkip(),
                    ),
                },
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutDictCrown(
                map={
                    "data": OutListCrown(
                        map=(
                            OutFieldCrown("a_"),
                            OutFieldCrown("b"),
                        ),
                    ),
                },
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_empty_models_dict(base_retort):
    layouts = make_layouts(
        base_retort,
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpDictCrown(
                map={},
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutDictCrown(
                map={},
                sieves={},
            ),
            extra_move=None,
        ),
    )


def test_empty_models_list(base_retort):
    layouts = make_layouts(
        base_retort,
        name_mapping(as_list=True),
        DEFAULT_NAME_MAPPING,
    )
    assert layouts == Layouts(
        InputNameLayout(
            crown=InpListCrown(
                map=(),
                extra_policy=ExtraSkip(),
            ),
            extra_move=None,
        ),
        OutputNameLayout(
            crown=OutListCrown(
                map=(),
            ),
            extra_move=None,
        ),
    )
