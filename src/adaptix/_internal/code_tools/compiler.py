import linecache
import weakref
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Callable
from threading import Lock
from typing import Any

from .code_builder import CodeBuilder


class ClosureCompiler(ABC):
    """Abstract class compiling closures"""

    @abstractmethod
    def compile(
        self,
        base_id: str,
        filename_maker: Callable[[str], str],
        builder: CodeBuilder,
        namespace: dict[str, Any],
    ) -> Callable:
        """Execute content of builder and return value that body returned (it is must be a closure).
        :param base_id: string that used to generate unique id
        :param filename_maker: function taking unique id and returning full filename
        :param builder: Builder containing the body of function that creates closure
        :param namespace: Global variables
        :return: closure object
        """


class LineCacheRegister:
    __slots__ = ("_active_linecache_refs", "_lock", "_name_to_idx")

    def __init__(self) -> None:
        self._lock = Lock()
        self._name_to_idx: dict[str, int] = defaultdict(lambda: 0)
        self._active_linecache_refs: set[weakref.ref[Any]] = set()

    def generate_unique_idx(self, name: str) -> int:
        with self._lock:
            idx = self._name_to_idx[name]
            self._name_to_idx[name] += 1
            return idx

    def register(self, unique_filename: str, source: str, anchor: Any) -> None:
        linecache.cache[unique_filename] = (
            len(source),
            None,
            source.splitlines(keepends=True),
            unique_filename,
        )

        def evict(ref: weakref.ref[Any]) -> None:
            self._active_linecache_refs.discard(ref)
            linecache.cache.pop(unique_filename, None)

        self._active_linecache_refs.add(weakref.ref(anchor, evict))


line_cache_register = LineCacheRegister()


class BasicClosureCompiler(ClosureCompiler):
    def _make_source_builder(self, builder: CodeBuilder) -> CodeBuilder:
        main_builder = CodeBuilder()

        main_builder += "def _closure_maker():"
        with main_builder:
            main_builder.extend(builder)

        return main_builder

    def _compile(self, source: str, unique_filename: str, namespace: dict[str, Any]):
        code_obj = compile(source, unique_filename, "exec")

        local_namespace: dict[str, Any] = {}
        exec(code_obj, namespace, local_namespace)  # noqa: S102
        closure = local_namespace["_closure_maker"]()
        line_cache_register.register(unique_filename=unique_filename, source=source, anchor=closure)
        return closure

    def _get_unique_id(self, base_id: str) -> str:
        idx = line_cache_register.generate_unique_idx(base_id)
        if idx == 0:
            return base_id
        return f"{base_id} {idx}"

    def compile(
        self,
        base_id: str,
        filename_maker: Callable[[str], str],
        builder: CodeBuilder,
        namespace: dict[str, Any],
    ) -> Callable:
        source = self._make_source_builder(builder).string()
        unique_id = self._get_unique_id(base_id)
        return self._compile(source, filename_maker(unique_id), namespace)
