# source: https://github.com/hsaeed3/hammad-python
# Micro-module ecosystem: a generic model factory that loads raw dicts into
# any dataclass target through a plain `Retort`, with optional recipe,
# and converts between model classes with `get_converter`.
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, List, Optional

from adaptix import P, loader
from adaptix.conversion import get_converter, link_function


class Priority(Enum):
    LOW = "low"
    HIGH = "high"


@dataclass
class TaskModel:
    id: int
    title: str
    priority: Priority
    due_at: Optional[datetime] = None
    labels: List[str] = field(default_factory=list)


@dataclass
class TaskSummary:
    id: int
    title: str
    is_urgent: bool


RAW_TASK = {
    "id": 1,
    "title": "Write tests",
    "priority": "high",
    "due_at": "2024-06-01T12:00:00+00:00",
    "labels": ["qa", "ci"],
}


def load_model(default_retort, obj: Any, target_type, retort_recipe=None):
    """Generic model factory: `retort.load(obj, target_type)` with an optional recipe"""
    retort = default_retort if retort_recipe is None else default_retort.extend(recipe=retort_recipe)
    return retort.load(obj, target_type)


def test_generic_dict_loading_into_dataclass(default_retort):
    assert load_model(default_retort, RAW_TASK, TaskModel) == TaskModel(
        id=1,
        title="Write tests",
        priority=Priority.HIGH,
        due_at=datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc),
        labels=["qa", "ci"],
    )


def test_generic_factory_is_reusable_for_different_targets(default_retort):
    @dataclass
    class Point:
        x: int
        y: int

    point = load_model(default_retort, {"x": 1, "y": 2}, Point)
    assert point == Point(1, 2)


def test_factory_accepts_custom_recipe(default_retort):
    @dataclass
    class Slug:
        value: str

    slug = load_model(
        default_retort,
        {"value": "Hello World"},
        Slug,
        retort_recipe=[loader(P[Slug].value, lambda value: value.lower().replace(" ", "-"))],
    )
    assert slug.value == "hello-world"


task_to_summary = get_converter(
    src=TaskModel,
    dst=TaskSummary,
    recipe=[
        link_function(lambda task: task.priority == Priority.HIGH, P[TaskSummary].is_urgent),
    ],
)


def test_get_converter_between_model_classes(default_retort):
    task = load_model(default_retort, RAW_TASK, TaskModel)
    summary = task_to_summary(task)
    assert summary == TaskSummary(id=1, title="Write tests", is_urgent=True)
