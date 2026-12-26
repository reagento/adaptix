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

from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass
class WorldConfig:
    width: int
    height: int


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
    "world": {"width": 100, "height": 80},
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


def load_config(default_retort, data: Dict) -> Config:
    return default_retort.load(data, Config)


def test_deeply_nested_tree_is_loaded(default_retort):
    assert load_config(default_retort, TOML_LIKE) == Config(
        world=WorldConfig(width=100, height=80),
        entity=EntityConfig(
            herbivore=HerbivoreConfig(nutritional_quality=5),
            predator=PredatorConfig(hp=150, speed=4, visual_radius=15, power=10),
            grass=GrassConfig(nutritional_quality=2),
        ),
        spawn=SpawnConfig(
            init=SpawnInitConfig(predator=5, herbivore=50, tree=20, grass=100, rock=10),
            interval=SpawnIntervalConfig(
                herbivore=SpawnInterval(interval=10, count=2),
                grass=SpawnInterval(interval=5, count=20),
                predator=SpawnInterval(interval=30, count=1),
            ),
        ),
        icon=IconConfig(
            predator="fox.png",
            herbivore="rabbit.png",
            tree="tree.png",
            grass="grass.png",
            rock="rock.png",
            default="unknown.png",
        ),
        starve=StarveConfig(power=3),
    )


def test_unannotated_class_attributes_are_not_fields(default_retort):
    # hp/speed/visual_radius are plain class attributes, only the annotated
    # nutritional_quality ends up as a field value
    assert load_config(default_retort, TOML_LIKE).entity.herbivore == HerbivoreConfig(nutritional_quality=5)
    assert HerbivoreConfig.hp == 100  # class attribute stays untouched


def test_missing_nested_section_raises(default_retort):
    broken = {k: v for k, v in TOML_LIKE.items() if k != "starve"}
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{Config.__module__}.Config'>",
            [NoRequiredFieldsLoadError({"starve"}, broken)],
        ),
        lambda: load_config(default_retort, broken),
    )


def test_roundtrip_dump_keeps_numeric_values(default_retort):
    config = load_config(default_retort, TOML_LIKE)
    dumped = default_retort.dump(config, Config)
    assert dumped["spawn"]["init"]["herbivore"] == 50
    assert dumped["entity"]["herbivore"] == {"nutritional_quality": 5}
