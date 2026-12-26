# source: https://github.com/bomzheg/aiogram_template
# Telegram bot template: converts library entities (aiogram `User`/`Chat`)
# into application DTOs with `link_function` bound to concrete fields,
# and loads the YAML config with the LOWER_KEBAB name style.
from dataclasses import dataclass
from enum import Enum
from typing import Optional

import pytest

from adaptix import NameStyle, P, name_mapping
from adaptix.conversion import get_converter, impl_converter, link_function


class ChatType(Enum):
    PRIVATE = "private"
    GROUP = "group"
    SUPERGROUP = "supergroup"
    CHANNEL = "channel"


@dataclass
class User:
    db_id: Optional[int]
    tg_id: int
    first_name: str
    username: Optional[str] = None


@dataclass
class Chat:
    db_id: Optional[int]
    tg_id: int
    type: ChatType
    title: str


@dataclass(frozen=True)
class DbConfig:
    dsn: str
    echo: bool


@dataclass(frozen=True)
class _Config:
    db: DbConfig


@dataclass(frozen=True)
class Paths:
    base_dir: str


@dataclass(frozen=True)
class Config:
    db: DbConfig


# Mimics aiogram's `types.User` and `types.Chat`
@dataclass
class TgUser:
    id: int
    first_name: str
    username: Optional[str] = None


@dataclass
class TgChat:
    id: int
    type: str
    title: str


user_tg_to_dto = get_converter(
    src=TgUser,
    dst=User,
    recipe=[
        link_function(lambda _: None, P[User].db_id),
        link_function(lambda user: user.id, P[User].tg_id),
    ],
)

chat_tg_to_dto = get_converter(
    src=TgChat,
    dst=Chat,
    recipe=[
        link_function(lambda _: None, P[Chat].db_id),
        link_function(lambda chat: chat.id, P[Chat].tg_id),
        link_function(lambda chat: ChatType[chat.type.upper()], P[Chat].type),
    ],
)


@pytest.fixture
def config_retort(default_retort):
    return default_retort.extend(recipe=[name_mapping(name_style=NameStyle.LOWER_KEBAB)])


@impl_converter(recipe=[link_function(lambda config, paths: config.db, P[Config].db)])
def make_config(config: _Config, paths: Paths) -> Config: ...


RAW_CONFIG = {
    "db": {
        "dsn": "postgresql://app:secret@localhost/db",
        "echo": False,
    },
}


def test_convert_tg_user_to_dto():
    user = user_tg_to_dto(TgUser(id=42, first_name="Pavel", username="pavel"))
    assert user == User(db_id=None, tg_id=42, first_name="Pavel", username="pavel")


def test_convert_tg_chat_to_dto_with_enum():
    chat = chat_tg_to_dto(TgChat(id=7, type="supergroup", title="Python"))
    assert chat == Chat(db_id=None, tg_id=7, type=ChatType.SUPERGROUP, title="Python")


def test_load_kebab_case_config(config_retort):
    assert config_retort.load(RAW_CONFIG, _Config) == _Config(
        db=DbConfig(dsn="postgresql://app:secret@localhost/db", echo=False),
    )


def test_build_config_with_paths(config_retort):
    assert make_config(config_retort.load(RAW_CONFIG, _Config), Paths(base_dir="/srv/app")) == Config(
        db=DbConfig(dsn="postgresql://app:secret@localhost/db", echo=False),
    )
