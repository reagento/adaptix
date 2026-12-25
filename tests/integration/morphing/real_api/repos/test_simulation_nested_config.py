# source: https://github.com/ApostolFet/Simulation
"""Adaptation of the `Simulation` ecosystem configuration.

The project models a world simulation with a deeply nested dataclass tree read
from TOML. A quirk of the original code: some fields are declared as plain
class attributes (``hp = 100`` without annotation), so they are **not**
dataclass fields and adaptix simply ignores them.
"""

from dataclasses import dataclass
from typing import Dict

from tests_helpers import raises_exc

from adaptix import Retort
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass
class WorldConfig:
    width: int
    hight: int


@dataclass
class HerbivoreConfig:
    # NOTE: the original repo declares hp/speed/visual_radius as class
    # attributes without annotations; only nutritional_quality is a real field
    hp = 100
    speed = 3
    visual_radius = 10
    nutritional_quality: int


@dataclass
class GrassConfig:
    nutritional_quality: int


@dataclass
class PredatorConfig:
    hp: int
    speed: int
    visual_radius: int
    power: int


@dataclass
class EntityConfig:
    herbivore: HerbivoreConfig
    predator: PredatorConfig
    grass: GrassConfig


@dataclass
class SpawnInterval:
    interval: int
    count: int


@dataclass
class SpawnInitConfig:
    predator: int
    herbivore: int
    tree: int
    grass: int
    rock: int


@dataclass
class SpawnIntervalConfig:
    herbivore: SpawnInterval
    grass: SpawnInterval
    predator: SpawnInterval


@dataclass
class SpawnConfig:
    init: SpawnInitConfig
    interval: SpawnIntervalConfig


@dataclass
class IconConfig:
    predator: str
    herbivore: str
    tree: str
    grass: str
    rock: str
    default: str


@dataclass
class StarveConfig:
    power: int


@dataclass
class Config:
    world: WorldConfig
    entity: EntityConfig
    spawn: SpawnConfig
    icon: IconConfig
    starve: StarveConfig


TOML_LIKE: Dict = {
    "world": {"width": 100, "hight": 80},
    "entity": {
        "herbivore": {"nutritional_quality": 5},
        "predator": {"hp": 150, "speed": 4, "visual_radius": 15, "power": 10},
        "grass": {"nutritional_quality": 2},
    },
    "spawn": {
        "init": {"predator": 5, "herbivore": 50, "tree": 20, "grass": 100, "rock": 10},
        "interval": {
            "herbivore": {"interval": 10, "count": 2},
            "grass": {"interval": 5, "count": 20},
            "predator": {"interval": 30, "count": 1},
        },
    },
    "icon": {
        "predator": "fox.png",
        "herbivore": "rabbit.png",
        "tree": "tree.png",
        "grass": "grass.png",
        "rock": "rock.png",
        "default": "unknown.png",
    },
    "starve": {"power": 3},
}


def load_config(data: Dict) -> Config:
    return Retort().load(data, Config)


def test_deeply_nested_tree_is_loaded():
    config = load_config(TOML_LIKE)
    assert config.world.width == 100
    assert config.entity.predator.power == 10
    assert config.spawn.interval.grass.count == 20
    assert config.icon.default == "unknown.png"


def test_unannotated_class_attributes_are_not_fields():
    config = load_config(TOML_LIKE)
    # hp/speed/visual_radius are plain class attributes, only the annotated
    # nutritional_quality ends up as a field value
    assert config.entity.herbivore.nutritional_quality == 5
    assert HerbivoreConfig.hp == 100  # class attribute stays untouched


def test_missing_nested_section_raises():
    broken = {k: v for k, v in TOML_LIKE.items() if k != "starve"}
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Config.__module__}.Config'>",
            [NoRequiredFieldsLoadError({"starve"}, broken)],
        ),
        lambda: load_config(broken),
    )


def test_roundtrip_dump_keeps_numeric_values():
    config = load_config(TOML_LIKE)
    dumped = Retort().dump(config, Config)
    assert dumped["spawn"]["init"]["herbivore"] == 50
    assert dumped["entity"]["herbivore"] == {"nutritional_quality": 5}
