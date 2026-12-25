import ast
import json
from pathlib import Path

import pytest
from tests_helpers import ByTrailSelector, ModelSpecSchema, cond_list, parametrize_model_spec

from adaptix import DebugTrail
from adaptix._internal.feature_requirement import (
    HAS_ATTRS_PKG,
    HAS_MSGSPEC_PKG,
    HAS_PY_312,
    HAS_PYDANTIC_PKG,
    HAS_SQLALCHEMY_PKG,
    Requirement,
)

REQUIREMENT_BY_NAME = {
    "HAS_PY_312": HAS_PY_312,
    "HAS_ATTRS_PKG": HAS_ATTRS_PKG,
    "HAS_MSGSPEC_PKG": HAS_MSGSPEC_PKG,
    "HAS_PYDANTIC_PKG": HAS_PYDANTIC_PKG,
    "HAS_SQLALCHEMY_PKG": HAS_SQLALCHEMY_PKG,
}

# Distribution name -> the requirement that guards its import.
# Used to auto-register requirements for test files that import optional packages.
OPTIONAL_PKG_REQUIREMENT: dict[str, Requirement] = {
    "attrs": HAS_ATTRS_PKG,
    "msgspec": HAS_MSGSPEC_PKG,
    "pydantic": HAS_PYDANTIC_PKG,
    "sqlalchemy": HAS_SQLALCHEMY_PKG,
}


def find_unmet_requirements(test_file: Path) -> list[str]:
    """Find unmet requirements registered for a test file.

    Requirements are registered in two ways:
    - automatically, from top-level imports of optional packages
      (see `OPTIONAL_PKG_REQUIREMENT`);
    - explicitly, in a sibling `<file>.reqs.json` file with the
      format ``{"requirements": ["HAS_MSGSPEC_PKG", ...]}``, for cases
      where the import is indirect.
    """
    requirements: dict[str, Requirement] = {}

    reqs_file = test_file.with_name(test_file.name + ".reqs.json")
    if reqs_file.is_file():
        for name in json.loads(reqs_file.read_text())["requirements"]:
            try:
                requirements[name] = REQUIREMENT_BY_NAME[name]
            except KeyError:
                raise ValueError(
                    f"Unknown requirement {name!r} in {reqs_file}; "
                    f"available: {sorted(REQUIREMENT_BY_NAME)}",
                ) from None

    try:
        tree = ast.parse(test_file.read_text())
    except SyntaxError:
        # The file may use syntax newer than the interpreter (e.g. PEP 695
        # generics on 3.10); the collection itself will report a proper error
        return []

    imported_pkgs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_pkgs.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            imported_pkgs.add(node.module.split(".", 1)[0])
    for pkg in imported_pkgs & OPTIONAL_PKG_REQUIREMENT.keys():
        requirements[pkg] = OPTIONAL_PKG_REQUIREMENT[pkg]

    return [name for name, requirement in requirements.items() if not requirement.is_met]


def pytest_ignore_collect(collection_path, config):
    """Ignore a test file importing an optional package that is not installed."""
    path = Path(str(collection_path))
    if path.suffix != ".py" or path.name == "conftest.py":
        return None
    if find_unmet_requirements(path):
        return True
    return None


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
