# source: https://github.com/lubaskin/dreamteams
"""Adaptation of `dreamteams`' bootstrap configuration.

Like `crudik`, the project reads its TOML config through a shared `Retort`,
but the models here are even stricter: ``slots=True, frozen=True, kw_only=True``.
The db section carries per-process connection pool caps used to size the
pgbouncer pool across API workers.
"""

import sys
from dataclasses import dataclass
from typing import Any, Dict, Optional

import pytest
from tests_helpers import raises_exc
from tests_helpers.pytest_tools import raises_exc_text

from adaptix import ExtraSkip, P, loader, name_mapping
from adaptix.conversion import coercer, get_converter, impl_converter
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass(slots=True, frozen=True, kw_only=True)
class DbConfig:
    user: str
    password: str
    host: str
    port: int
    db_name: str
    # Collective per-process caps shared across all API workers.
    max_total_pool_size: int
    max_total_overflow: int

    def per_worker_pool_size(self, workers: int) -> int:
        return self.max_total_pool_size // workers


@dataclass(slots=True, frozen=True, kw_only=True)
class CorsConfig:
    origins: list[str]
    allow_credentials: bool = False


@dataclass(slots=True, frozen=True, kw_only=True)
class ServerConfig:
    host: str
    port: int
    root_path: str = ""


@dataclass(slots=True, frozen=True, kw_only=True)
class SuperuserConfig:
    login: str
    password: str
    email: Optional[str] = None


@dataclass(slots=True, frozen=True, kw_only=True)
class Config:
    db: DbConfig
    cors: CorsConfig
    server: ServerConfig
    superuser: SuperuserConfig


TOML_LIKE: Dict = {
    "db": {
        "user": "dreamteams",
        "password": "dream-pass",
        "host": "pg.internal",
        "port": 5432,
        "db_name": "dreamteams",
        "max_total_pool_size": 40,
        "max_total_overflow": 20,
    },
    "cors": {"origins": ["https://dreamteams.example"], "allow_credentials": True},
    "server": {"host": "0.0.0.0", "port": 8000},  # noqa: S104 - test fixture
    "superuser": {"login": "root", "password": "root-pass", "email": "root@example.com"},
}


def test_full_config_is_loaded(default_retort):
    assert default_retort.load(TOML_LIKE, Config) == Config(
        db=DbConfig(
            user="dreamteams",
            password="dream-pass",  # noqa: S106 - test fixture
            host="pg.internal",
            port=5432,
            db_name="dreamteams",
            max_total_pool_size=40,
            max_total_overflow=20,
        ),
        cors=CorsConfig(origins=["https://dreamteams.example"], allow_credentials=True),
        server=ServerConfig(host="0.0.0.0", port=8000),  # noqa: S104 - test fixture
        superuser=SuperuserConfig(
            login="root",
            password="root-pass",  # noqa: S106 - test fixture
            email="root@example.com",
        ),
    )


def test_frozen_models_stay_frozen_after_load(default_retort):
    config = default_retort.load(TOML_LIKE, Config)
    with pytest.raises(AttributeError):
        config.db.port = 1234  # type: ignore[misc]


def test_pool_cap_helper_divides_across_workers(default_retort):
    config = default_retort.load(TOML_LIKE, Config)
    assert config.db.per_worker_pool_size(4) == 10


def test_missing_section_raises(default_retort):
    broken = {k: v for k, v in TOML_LIKE.items() if k != "superuser"}
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Config.__module__}.Config'>",
            [NoRequiredFieldsLoadError({"superuser"}, broken)],
        ),
        lambda: default_retort.load(broken, Config),
    )


def test_dump_reconstructs_identical_payload(default_retort):
    config = default_retort.load(TOML_LIKE, Config)
    expected = {**TOML_LIKE, "server": {**TOML_LIKE["server"], "root_path": ""}}
    assert default_retort.dump(config, Config) == expected


# The exporter half of the project (`dreamteams_exporter/adapters/http/client.py`)
# loads the main API responses with a dedicated retort: nested sub-objects are
# flattened into `<field>_id` columns, extra API fields are skipped, and value
# objects are converted into lists with `@impl_converter` coercers.


@dataclass(frozen=True)
class User:
    # the wire shape nests the user inside `organizer`/`participant` sub-objects
    organizer_id: Optional[str] = None
    participant_id: Optional[str] = None
    # the API sends many more fields, they are skipped
    name: str = ""


def _extract_id(payload: Optional[Dict[str, Any]]) -> Optional[str]:
    if payload is None:
        return None
    return str(payload["id"])


@pytest.fixture
def exporter_retort(default_retort):
    return default_retort.extend(
        recipe=[
            name_mapping(
                User,
                map={
                    "organizer_id": "organizer",
                    "participant_id": "participant",
                },
                extra_in=ExtraSkip(),
            ),
            loader(P[User].organizer_id, _extract_id),
            loader(P[User].participant_id, _extract_id),
            name_mapping(User, extra_in=ExtraSkip()),
        ],
    )


def test_nested_sub_object_is_flattened_into_id(exporter_retort):
    # the wire nests the user, the retort pulls `id` out of the sub-object
    assert exporter_retort.load(
        {"organizer": {"id": "org-1", "name": "Org"}, "participant": None, "name": "Ivan"},
        User,
    ) == User(organizer_id="org-1", participant_id=None, name="Ivan")


def test_extra_api_fields_are_skipped(exporter_retort):
    # `extra_in=ExtraSkip()` drops every key that is not mapped to a field
    assert exporter_retort.load({"organizer": None, "name": "Ivan", "unknown": 1}, User) == User(
        name="Ivan",
    )


# `dreamteams/application/common/dto/application_form.py`: value objects
# (subclasses of `list`) are converted into plain lists of models by an
# `@impl_converter` recipe registered on the conversion function.
class ApplicationFormFields(list):
    """Value object: an ordered collection of form fields"""


@dataclass(frozen=True)
class FieldModel:
    id: str
    value: str


@dataclass(frozen=True)
class ApplicationForm:
    """Domain entity carrying the value object (as in dreamteams)"""

    id: str
    fields: ApplicationFormFields


@dataclass(frozen=True)
class ApplicationFormModel:
    id: str
    fields: list[FieldModel]


def _fields_to_models(fields: ApplicationFormFields) -> list[FieldModel]:
    return [FieldModel(id=str(i), value=str(field)) for i, field in enumerate(fields)]


@impl_converter(recipe=[coercer(ApplicationFormFields, list[FieldModel], func=_fields_to_models)])
def to_application_form_model(form: ApplicationForm) -> ApplicationFormModel: ...


def test_impl_converter_coerces_value_object_into_list():
    # the coercer registered in the recipe converts the VO into a list of models;
    # the recipe is looked up automatically when the converter is built
    model = to_application_form_model(
        ApplicationForm(id="form-1", fields=ApplicationFormFields(["a", "b"])),
    )
    assert model == ApplicationFormModel(
        id="form-1",
        fields=[FieldModel(id="0", value="a"), FieldModel(id="1", value="b")],
    )


def test_get_converter_does_not_see_module_level_impl_converter():
    # Control: `get_converter` builds its own converter and does NOT pick up
    # the recipe registered via `@impl_converter` on another function; the
    # same coercer must be passed explicitly (as the project does in tests)
    form = ApplicationFormFields(["a"])
    # The error text differs across implementations: on pypy310 the `list`
    # subclass passes the shape introspection and the failure happens deeper
    # (the source type is not recognized as a model), on pypy311+ and CPython
    # the source is reported as not a model right away without the hint
    if sys.version_info[:2] == (3, 10) and getattr(sys, "pypy_version_info", None) is not None:
        raises_exc_text(
            lambda: get_converter(ApplicationFormFields, list[FieldModel]),
            """
            adaptix.ProviderNotFoundError: Cannot produce converter for <Signature (src: {module}.ApplicationFormFields, /) -> list[{module}.FieldModel]>
              × Cannot create top-level coercer
              ╰──▷ Cannot find coercer
                   Linking: ‹src: ApplicationFormFields› ──▷ list[FieldModel]
                   Hint: Type ‹ApplicationFormFields› is not recognized as model. Did your forget `@dataclass` decorator? Check documentation what model kinds are supported
            """,
            {"{module}": __name__},
        )
    else:
        raises_exc_text(
            lambda: get_converter(ApplicationFormFields, list[FieldModel]),
            """
            adaptix.ProviderNotFoundError: Cannot produce converter for <Signature (src: {module}.ApplicationFormFields, /) -> list[{module}.FieldModel]>
              × Cannot create top-level coercer
              ╰──▷ Cannot find coercer
                   Linking: ‹src: ApplicationFormFields› ──▷ list[FieldModel]
            """,
            {"{module}": __name__},
        )
    converter = get_converter(
        ApplicationFormFields,
        list[FieldModel],
        recipe=[coercer(ApplicationFormFields, list[FieldModel], func=_fields_to_models)],
    )
    assert converter(form) == [FieldModel(id="0", value="a")]
