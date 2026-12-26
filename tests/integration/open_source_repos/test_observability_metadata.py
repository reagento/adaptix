# source: https://github.com/toltec-astro/tolteca_db
# Astronomical observation DB on DuckDB: typed JSON metadata is stored in
# SQLAlchemy columns via `AdaptixJSON`. Product metadata is a union
# discriminated by a `Literal` field.
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Literal, Optional, Union

import pytest
from sqlalchemy import JSON, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from adaptix import name_mapping
from adaptix.integrations.sqlalchemy import AdaptixJSON

# Union discrimination: `TelInterfaceMeta` has an explicit Literal discriminator
# DuckDB only supports JSON (not JSONB), so the shared impl must be passed explicitly
_json_type = JSON()


def adaptix_json_type(retort, metadata_type):
    return AdaptixJSON(retort, metadata_type, impl=_json_type)


@dataclass
class RawObsMeta:
    obs_datetime: datetime
    project: str
    product_kind: Literal["raw"]
    elevation_deg: Optional[float] = None


@dataclass
class ReducedObsMeta:
    obs_datetime: datetime
    project: str
    product_kind: Literal["reduced"]
    rms_sigma: float


AnyDataProdMeta = Union[RawObsMeta, ReducedObsMeta]


@dataclass
class ProcessContext:
    pipeline: str
    started_at: datetime
    steps: List[str] = field(default_factory=list)


@pytest.fixture
def record_cls(default_retort):
    # The model is declared inside a fixture, because its JSON column type
    # must be bound to the `default_retort` retort, which is only available there.
    class Base(DeclarativeBase):
        pass

    class DataProdRecord(Base):
        __tablename__ = "data_prod"

        id: Mapped[int] = mapped_column(primary_key=True)
        meta: Mapped[AnyDataProdMeta] = mapped_column(adaptix_json_type(default_retort, AnyDataProdMeta))
        process: Mapped[Optional[ProcessContext]] = mapped_column(
            adaptix_json_type(default_retort, ProcessContext),
            nullable=True,
        )

    return DataProdRecord


@pytest.fixture
def engine(record_cls):
    engine = create_engine("sqlite://")
    try:
        record_cls.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()


def test_store_and_load_typed_metadata(engine, record_cls):
    with sessionmaker(engine)() as session:
        session.add(
            record_cls(
                meta=RawObsMeta(
                    obs_datetime=datetime(2024, 6, 1, 3, 0, 0, tzinfo=timezone.utc),
                    project="TOLTEC-2024",
                    product_kind="raw",
                    elevation_deg=32.0,
                ),
                process=ProcessContext(
                    pipeline="reduce",
                    started_at=datetime(2024, 6, 2, 0, 0, 0, tzinfo=timezone.utc),
                ),
            ),
        )
        session.commit()

    with sessionmaker(engine)() as session:
        record = session.scalars(select(record_cls)).one()
        # The JSON column is loaded back into the exact dataclass of the union
        assert isinstance(record.meta, RawObsMeta)
        assert record.meta.project == "TOLTEC-2024"
        assert record.meta.elevation_deg == 32.0
        assert record.process is not None
        assert record.process.pipeline == "reduce"


def test_union_discrimination_by_literal(engine, record_cls):
    with sessionmaker(engine)() as session:
        session.add(
            record_cls(
                meta=ReducedObsMeta(
                    obs_datetime=datetime(2024, 6, 1, 3, 0, 0, tzinfo=timezone.utc),
                    project="TOLTEC-2024",
                    product_kind="reduced",
                    rms_sigma=0.012,
                ),
            ),
        )
        session.commit()

    with sessionmaker(engine)() as session:
        record = session.scalars(select(record_cls)).one()
        assert isinstance(record.meta, ReducedObsMeta)
        assert record.meta.rms_sigma == 0.012
        assert record.process is None


def test_metadata_roundtrip_through_json_type(default_retort):
    json_type = adaptix_json_type(default_retort, AnyDataProdMeta)
    meta = RawObsMeta(
        obs_datetime=datetime(2024, 6, 1, 3, 0, 0, tzinfo=timezone.utc),
        project="TOLTEC-2024",
        product_kind="raw",
    )
    stored = json_type.process_bind_param(meta, None)
    assert stored == {
        "obs_datetime": "2024-06-01T03:00:00+00:00",
        "project": "TOLTEC-2024",
        "product_kind": "raw",
        "elevation_deg": None,
    }
    loaded = json_type.process_result_value(stored, None)
    assert loaded == meta


def test_null_values_pass_through(default_retort):
    json_type = adaptix_json_type(default_retort, ProcessContext)
    assert json_type.process_bind_param(None, None) is None
    assert json_type.process_result_value(None, None) is None


# The API layer renames internal model fields to shorter API names,
# so `source_uri` (the tolteca_v2 field name) is exposed as `source`.
@dataclass
class SourceInfoModel:
    source_uri: str  # FileLoc - file:// URI
    interface: str  # Interface ID (toltec0, toltec1, etc.)
    roach: Optional[int]  # Roach number
    master: Optional[str] = None  # Master type - optional for tolteca_v2 compatibility


@pytest.fixture
def api_retort(default_retort):
    return default_retort.extend(
        recipe=[
            name_mapping(
                SourceInfoModel,  # Apply mapping only to SourceInfoModel
                map={
                    "source_uri": "source",  # Map internal name to API name
                },
            ),
        ],
    )


def test_internal_field_is_loaded_from_api_name(api_retort):
    info = api_retort.load(
        {"source": "file://tcs-123456-0-0", "interface": "toltec0", "roach": 3, "master": "tcs"},
        SourceInfoModel,
    )
    assert info == SourceInfoModel(source_uri="file://tcs-123456-0-0", interface="toltec0", roach=3, master="tcs")


def test_dump_uses_api_name(api_retort):
    dumped = api_retort.dump(
        SourceInfoModel(source_uri="file://ics-654321-0-0", interface="toltec1", roach=None, master=None),
        SourceInfoModel,
    )
    assert dumped == {
        "source": "file://ics-654321-0-0",
        "interface": "toltec1",
        "roach": None,
        "master": None,
    }
    # The internal name is not used on the API side
    assert "source_uri" not in dumped
