import gc
import linecache
import traceback
from dataclasses import dataclass
from typing import Optional

from adaptix import Retort
from adaptix._internal.code_tools.code_builder import CodeBuilder
from adaptix._internal.code_tools.compiler import BasicClosureCompiler


@dataclass
class _Point:
    x: int
    y: int


@dataclass
class _Node:
    value: int
    next_node: Optional["_Node"] = None


def _adaptix_linecache_keys() -> set[str]:
    return {key for key in linecache.cache if key.startswith("<adaptix ")}


def test_compiled_retort_linecache_evicted_on_gc():
    gc.collect()
    baseline_keys = _adaptix_linecache_keys()

    for _ in range(20):
        retort = Retort()
        assert retort.load({"x": 1, "y": 2}, _Point) == _Point(1, 2)
        assert retort.dump(_Point(1, 2)) == {"x": 1, "y": 2}
        del retort

    gc.collect()
    assert _adaptix_linecache_keys() - baseline_keys == set()


def test_recursive_model_linecache_evicted_on_gc():
    gc.collect()
    baseline_keys = _adaptix_linecache_keys()

    for _ in range(10):
        retort = Retort()
        loaded = retort.load({"value": 1, "next_node": {"value": 2}}, _Node)
        assert loaded == _Node(1, _Node(2))
        assert retort.dump(loaded) == {"value": 1, "next_node": {"value": 2, "next_node": None}}
        del retort

    gc.collect()
    assert _adaptix_linecache_keys() - baseline_keys == set()


def test_linecache_kept_while_closure_alive_and_evicted_after():
    compiler = BasicClosureCompiler()
    builder = CodeBuilder()
    builder += """
        def _boom():
            raise RuntimeError("sentinel failure")
        return _boom
    """
    filenames: list[str] = []

    def make_filename(uid: str) -> str:
        name = f"<adaptix test {uid}>"
        filenames.append(name)
        return name

    closure = compiler.compile("boom_case", make_filename, builder, {})
    filename = filenames[0]
    assert filename in linecache.cache

    with_source = ""
    try:
        closure()
    except RuntimeError as err:
        with_source = "".join(traceback.format_exception(err))

    assert 'raise RuntimeError("sentinel failure")' in with_source
    assert filename in linecache.cache

    del closure
    gc.collect()
    assert filename not in linecache.cache
