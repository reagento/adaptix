import pytest

from adaptix import Retort


# These tests reproduce retorts of real production projects, so their retort
# must have fixed settings. The package-level `default_retort` fixture overrides
# the global one and does not parametrize it with `strict_coercion` and
# `debug_trail`.
#
# Tests must not construct retorts directly, they have to build them from
# this fixture: tests request `default_retort` in their signature and derive
# the needed retort from it with `replace` or `extend(recipe=[...])`.
#
# The `debug_ctx` accumulator is already added to the recipe, so tests
# must not add it themselves.
@pytest.fixture
def default_retort(debug_ctx) -> Retort:
    return Retort(recipe=[debug_ctx.accum])
