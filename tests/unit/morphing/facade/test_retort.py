import pytest
from tests_helpers import PlaceholderProvider, full_match

from adaptix import DebugTrail


def test_retort_replace(base_retort):
    retort = base_retort.extend(recipe=[PlaceholderProvider(1)])
    replaced_retort = retort.replace(debug_trail=DebugTrail.ALL, strict_coercion=True)

    assert replaced_retort._debug_trail == DebugTrail.ALL
    assert replaced_retort._strict_coercion is True
    assert not replaced_retort._loader_cache
    assert not replaced_retort._dumper_cache


def test_retort_extend(base_retort):
    recipe_before_extend = tuple(base_retort._get_full_recipe())
    to_extend = (PlaceholderProvider(2), PlaceholderProvider(3))
    extended_retort = base_retort.extend(recipe=to_extend)

    assert base_retort._get_full_recipe() == recipe_before_extend
    # Extended providers are put before the recipe of the original retort
    assert extended_retort._get_full_recipe()[1:len(to_extend) + 1] == to_extend
    assert len(extended_retort._get_full_recipe()) == len(recipe_before_extend) + len(to_extend)
    assert not extended_retort._loader_cache
    assert not extended_retort._dumper_cache


def test_hashability(base_retort):
    hash(base_retort)


def test_generic_class_inferring(base_retort):
    with pytest.raises(
        ValueError,
        match=full_match(
            "Cannot infer the actual type of generic class instance (<class 'list'>),"
            " you have to explicitly pass the type of object",
        ),
    ):
        base_retort.dump([1, 2, 3])
