from typing import Literal, NoReturn, Union

from ..common import Dumper, Loader
from ..feature_requirement import HAS_PY_315
from ..provider.essential import CannotProvide, DirectMediator, Mediator
from ..provider.loc_stack_filtering import LastLocChecker, LocStack
from ..provider.located_request import LocatedRequest
from ..provider.location import GenericParamLoc, TypeHintLoc
from ..provider.methods_provider import method_handler
from ..type_tools import BaseNormType, is_subclass_soft, normalize_type, strip_tags
from .json_schema.definitions import JSONSchema
from .json_schema.request_cls import JSONSchemaRequest
from .provider_template import MorphingProvider
from .request_cls import DumperRequest, LoaderRequest


class SentinelInstanceLSC(LastLocChecker):
    def _check_location(self, mediator: DirectMediator, loc: TypeHintLoc) -> bool:
        return isinstance(loc.type, sentinel)


class IsSentinelRequest(LocatedRequest[bool]):
    pass


class SentinelProvider(MorphingProvider):
    def _raise_error(self, target: str) -> NoReturn:
        raise CannotProvide(
            f"Sentinels are not meant to be represented externally, so they do not have {target}."
            " It can be used only inside unions",
            is_terminal=True,
            is_demonstrative=True,
        )

    def provide_loader(self, mediator: Mediator[Loader], request: LoaderRequest) -> Loader:
        self._raise_error("loader")

    def provide_dumper(self, mediator: Mediator[Dumper], request: DumperRequest) -> Dumper:
        self._raise_error("dumper")

    def provide_json_schema(self, mediator: Mediator, request: JSONSchemaRequest) -> JSONSchema:
        self._raise_error("JSON Schema")

    @method_handler
    def provide_is_sentinel(self, mediator: Mediator, request: IsSentinelRequest) -> bool:
        return True


def check_is_sentinel(mediator: Mediator, loc_stack: LocStack) -> bool:
    try:
        return mediator.provide(IsSentinelRequest(loc_stack=loc_stack))
    except CannotProvide:
        return False


def _matches_union_case(case: BaseNormType, value: object) -> bool:
    case = strip_tags(case)
    if case.origin is Literal:
        return any(type(value) is type(arg) and value == arg for arg in case.args)
    if isinstance(case.origin, type):
        return is_subclass_soft(type(value), case.origin)
    return value is case.origin


def is_sentinel_default(mediator: Mediator, loc_stack: LocStack, value: object) -> bool:
    try:
        norm = normalize_type(loc_stack.last.type)
    except ValueError:
        pass
    else:
        if norm.origin is Union:
            for pos, case in enumerate(norm.args):
                case_loc = GenericParamLoc(type=case.source, generic_pos=pos)
                if _matches_union_case(case, value) and check_is_sentinel(mediator, loc_stack.append_with(case_loc)):
                    return True

    # A default may have a more specific type than the field annotation (e.g. Any).
    value_type = value if HAS_PY_315 and isinstance(value, sentinel) else type(value)
    return check_is_sentinel(mediator, loc_stack.replace_last_type(value_type))
