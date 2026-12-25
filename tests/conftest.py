import json
from pathlib import Path

import pytest
from tests_helpers import ByTrailSelector, ModelSpecSchema, cond_list, parametrize_model_spec

from adaptix import DebugTrail
from adaptix._internal import feature_requirement
from adaptix._internal.feature_requirement import (
    HAS_ATTRS_PKG,
    HAS_MSGSPEC_PKG,
    HAS_PY_312,
    HAS_PYDANTIC_PKG,
    HAS_SQLALCHEMY_PKG,
)


def _build_requirement_by_name() -> dict[str, feature_requirement.Requirement]:
    """Collect all `HAS_*` requirements of the `feature_requirement` module."""
    return {
        name: requirement
        for name, requirement in vars(feature_requirement).items()
        if name.startswith("HAS_") and isinstance(requirement, feature_requirement.Requirement)
    }


REQUIREMENT_BY_NAME = _build_requirement_by_name()


def pytest_ignore_collect(collection_path, config):
    """Ignore a test file whose sibling `<file>.reqs.json` requirement is not met.

    For a test file `test_foo.py` the sidecar is `test_foo.reqs.json` (the
    `.py` suffix is replaced with `.reqs.json`). The JSON file has the format
    ``{"requirements": ["HAS_MSGSPEC_PKG", ...]}``, where every name refers
    to a requirement from `REQUIREMENT_BY_NAME`. The test file is skipped only
    if at least one of the listed requirements is not met.
    """
    path = Path(str(collection_path))
    if not path.name.endswith(".py"):
        return None
    reqs_file = path.with_suffix(".reqs.json")
    if not reqs_file.is_file():
        return None

    requirements = json.loads(reqs_file.read_text())["requirements"]
    unknown = set(requirements) - set(REQUIREMENT_BY_NAME)
    if unknown:
        raise ValueError(
            f"Unknown requirements {sorted(unknown)} in {reqs_file}; "
            f"available: {sorted(REQUIREMENT_BY_NAME)}",
        )
    if all(REQUIREMENT_BY_NAME[name].is_met for name in requirements):
        return None
    return True


@pytest.fixture(params=[False, True], ids=lambda x: f"strict_coercion={x}")
def strict_coercion(request):
    return request.param


@pytest.fixture(params=[DebugTrail.DISABLE, DebugTrail.FIRST, DebugTrail.ALL])
def debug_trail(request):
    return request.param


@pytest.fixture
def trail_select(debug_trail):
    return ByTrailSelector(debug_trail)


@pytest.fixture
def model_spec() -> ModelSpecSchema:
    ...


@pytest.fixture
def src_model_spec() -> ModelSpecSchema:
    ...


@pytest.fixture
def dst_model_spec() -> ModelSpecSchema:
    ...


def pytest_generate_tests(metafunc):
    parametrize_model_spec("model_spec", metafunc)
    parametrize_model_spec("src_model_spec", metafunc)
    parametrize_model_spec("dst_model_spec", metafunc)


collect_ignore_glob = [
    *cond_list(not HAS_PY_312, ["*_312.py"]),
    *cond_list(not HAS_ATTRS_PKG, ["*_attrs.py", "*_attrs_*.py", "**/attrs/**"]),
    *cond_list(not HAS_PYDANTIC_PKG, ["*_pydantic.py", "*_pydantic_*.py", "**/pydantic/**"]),
    *cond_list(not HAS_SQLALCHEMY_PKG, ["*_sqlalchemy.py", "*_sqlalchemy_*.py", "**/sqlalchemy/**"]),
    *cond_list(not HAS_MSGSPEC_PKG, ["*_msgspec.py", "*_msgspec_*.py", "**/msgspec/**"]),
]
