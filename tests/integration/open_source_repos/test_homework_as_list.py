# source: https://github.com/lubaskin/student_journal
# School journal: legacy REST API encodes models as lists and booleans as 1/0.
# `name_mapping(as_list=True)` plus a custom `bool` loader adapts the entities
# to that wire format.
from dataclasses import dataclass

import pytest

from adaptix import dumper, loader, name_mapping


@dataclass
class HomeTask:
    title: str
    description: str
    is_done: bool


@dataclass
class Lesson:
    name: str
    room: str
    home_task: HomeTask


# The generic retort for the new JSON API
@pytest.fixture
def lesson_retort(default_retort):
    return default_retort.replace(strict_coercion=False)


# The legacy retort: models travel as lists, booleans as 1/0
@pytest.fixture
def home_task_to_list_retort(default_retort):
    return default_retort.extend(
        recipe=[
            loader(
                bool,
                lambda x: bool(x),
            ),
            dumper(
                bool,
                lambda x: 1 if x is True else 0,
            ),
            name_mapping(
                HomeTask,
                as_list=True,
            ),
            name_mapping(
                Lesson,
                as_list=True,
            ),
        ],
    )


LEGACY_PAYLOAD = [
    "Algebra",  # title
    "Solve the equations",  # description
    1,  # is_done
]

NEW_API_PAYLOAD = {
    "title": "Algebra",
    "description": "Solve the equations",
    "is_done": True,
}

LEGACY_LESSON_PAYLOAD = [
    "Math",
    "101",
    LEGACY_PAYLOAD,
]


def test_load_home_task_from_list(home_task_to_list_retort):
    home_task = home_task_to_list_retort.load(LEGACY_PAYLOAD, HomeTask)
    assert home_task == HomeTask(
        title="Algebra",
        description="Solve the equations",
        is_done=True,
    )


def test_load_home_task_with_numeric_bool(home_task_to_list_retort):
    assert home_task_to_list_retort.load(["Physics", "Measure the period", 0], HomeTask) == HomeTask(
        title="Physics",
        description="Measure the period",
        is_done=False,
    )


def test_dump_home_task_as_list_with_numeric_bool(home_task_to_list_retort):
    dumped = home_task_to_list_retort.dump(
        HomeTask(title="Physics", description="Measure the period", is_done=False),
    )
    assert dumped == ["Physics", "Measure the period", 0]


def test_legacy_home_task_roundtrip(home_task_to_list_retort):
    home_task = HomeTask(title="Algebra", description="Solve", is_done=True)
    assert (
        home_task_to_list_retort.load(
            home_task_to_list_retort.dump(home_task),
            HomeTask,
        )
        == home_task
    )


def test_nested_legacy_lesson(home_task_to_list_retort):
    assert home_task_to_list_retort.load(LEGACY_LESSON_PAYLOAD, Lesson) == Lesson(
        name="Math",
        room="101",
        home_task=HomeTask(title="Algebra", description="Solve the equations", is_done=True),
    )


def test_new_api_payload_uses_default_retort(lesson_retort):
    home_task = lesson_retort.load(NEW_API_PAYLOAD, HomeTask)
    assert home_task.is_done is True
    dumped = lesson_retort.dump(home_task)
    assert dumped["is_done"] is True
