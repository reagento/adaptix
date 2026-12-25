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

from adaptix import Retort
from adaptix.integrations.sqlalchemy import AdaptixJSON

# Union discrimination: `TelInterfaceMeta` has an explicit Literal discriminator
_retort = Retort()
# DuckDB only supports JSON (not JSONB), so the shared impl must be passed explicitly
_json_type = JSON()


def adaptix_json_type(metadata_type):
    return AdaptixJSON(_retort, metadata_type, impl=_json_type)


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


class Base(DeclarativeBase):
    pass


class DataProdRecord(Base):
    __tablename__ = "data_prod"

    id: Mapped[int] = mapped_column(primary_key=True)
    meta: Mapped[AnyDataProdMeta] = mapped_column(adaptix_json_type(AnyDataProdMeta))
    process: Mapped[Optional[ProcessContext]] = mapped_column(adaptix_json_type(ProcessContext), nullable=True)


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()


def test_store_and_load_typed_metadata(engine):
    with sessionmaker(engine)() as session:
        session.add(
            DataProdRecord(
                meta=RawObsMeta(
                    obs_datetime=datetime(2024, 6, 1, 3, 0, 0, tzinfo=timezone.utc),
                    project="TOLTEC-2024",
                    product_kind="raw",
                    elevation_deg=32.0,
                ),
                process=ProcessContext(pipeline="reduce", started_at=datetime(2024, 6, 2, 0, 0, 0, tzinfo=timezone.utc)),
            ),
        )
        session.commit()

    with sessionmaker(engine)() as session:
        record = session.scalars(select(DataProdRecord)).one()
        # The JSON column is loaded back into the exact dataclass of the union
        assert isinstance(record.meta, RawObsMeta)
        assert record.meta.project == "TOLTEC-2024"
        assert record.meta.elevation_deg == 32.0
        assert record.process is not None
        assert record.process.pipeline == "reduce"


def test_union_discrimination_by_literal(engine):
    with sessionmaker(engine)() as session:
        session.add(
            DataProdRecord(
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
        record = session.scalars(select(DataProdRecord)).one()
        assert isinstance(record.meta, ReducedObsMeta)
        assert record.meta.rms_sigma == 0.012
        assert record.process is None


def test_metadata_roundtrip_through_json_type():
    json_type = adaptix_json_type(AnyDataProdMeta)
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


def test_null_values_pass_through():
    json_type = adaptix_json_type(ProcessContext)
    assert json_type.process_bind_param(None, None) is None
    assert json_type.process_result_value(None, None) is None
