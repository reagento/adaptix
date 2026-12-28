import pytest

import adaptix
from adaptix._internal.model_tools import definitions


@pytest.mark.parametrize(
    "name",
    ["Default", "NoDefault", "DefaultValue", "DefaultFactory", "DefaultFactoryWithSelf"],
)
def test_default_types_are_exported(name):
    assert name in adaptix.__all__
    assert getattr(adaptix, name) is getattr(definitions, name)
