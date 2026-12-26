# source: https://github.com/arynyklas/tg_gifts_notifier
"""Adaptation of `tg_gifts_notifier` star-gift persistence.

The notifier keeps a versioned JSON file of Telegram Star gifts in a
``slots=True, kw_only=True`` dataclass. A plain `default_retort` is used on purpose:
adaptix skips unknown keys by default, which lets newer versions drop legacy
``sticker_file_id`` keys without any migration code.
"""

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from tests_helpers import raises_exc, with_trail

from adaptix.load_error import AggregateLoadError, TypeLoadError


@dataclass(slots=True, kw_only=True)
class StarGiftData:
    id: int
    number: int
    price: int
    convert_price: int
    available_amount: int
    total_amount: int
    require_premium: bool = False
    user_limited: Optional[int] = None
    is_limited: bool = False
    first_appearance_timestamp: Optional[int] = None
    last_sale_timestamp: Optional[int] = None
    sticker_message_id: Optional[int] = None
    upgrade_sticker_message_id: Optional[int] = None
    message_id: Optional[int] = None
    is_upgradable: bool = False
    # `None` means Telegram advertises no upgrade price for this gift.
    upgrade_stars: Optional[int] = None
    # Set when an announcement was intended, cleared when its text is posted.
    announce_pending: bool = False


@dataclass(slots=True, kw_only=True)
class StarGiftsFile:
    version: int = 1  # legacy files have no "version" key
    star_gifts: List[StarGiftData] = field(default_factory=list)


# The `default_retort` fixture is used on purpose:
# adaptix skips unknown keys by default.

LEGACY_FILE: Dict[str, Any] = {
    "star_gifts": [
        {
            # legacy keys that no longer exist in the model
            "sticker_file_id": "AgACAgQAAxk...",
            "sticker_file_name": "gift.webm",
            "id": 1,
            "number": 123,
            "price": 100,
            "convert_price": 50,
            "available_amount": 10,
            "total_amount": 1000000,
            "is_limited": True,
            "first_appearance_timestamp": 1700000000,
        },
    ],
}

CURRENT_FILE: Dict[str, Any] = {
    "version": 1,
    "star_gifts": [
        {
            **LEGACY_FILE["star_gifts"][0],
            "sticker_file_id": None,
            "upgrade_stars": 150,
            "is_upgradable": True,
        },
    ],
}


def test_legacy_file_loads_dropping_unknown_keys(default_retort):
    # `version` falls back to its default for legacy files without the key,
    # and unknown legacy keys are dropped
    assert default_retort.load(LEGACY_FILE, StarGiftsFile) == StarGiftsFile(
        version=1,
        star_gifts=[
            StarGiftData(
                id=1,
                number=123,
                price=100,
                convert_price=50,
                available_amount=10,
                total_amount=1000000,
                is_limited=True,
                first_appearance_timestamp=1700000000,
            ),
        ],
    )


def test_current_file_roundtrip(default_retort):
    gifts_file = default_retort.load(CURRENT_FILE, StarGiftsFile)
    dumped = default_retort.dump(gifts_file, StarGiftsFile)
    # The dump carries all fields (no omit_default), and legacy keys are dropped
    expected: Dict[str, Any] = {
        "version": 1,
        "star_gifts": [dataclasses.asdict(gifts_file.star_gifts[0])],
    }
    assert dumped == expected


def test_defaults_fill_optional_fields(default_retort):
    minimal = {
        "star_gifts": [
            {
                "id": 2,
                "number": 1,
                "price": 10,
                "convert_price": 5,
                "available_amount": 1,
                "total_amount": 2,
                "is_limited": False,
            },
        ],
    }
    # All the optional fields and defaults are filled in
    assert default_retort.load(minimal, StarGiftsFile) == StarGiftsFile(
        star_gifts=[
            StarGiftData(
                id=2,
                number=1,
                price=10,
                convert_price=5,
                available_amount=1,
                total_amount=2,
                is_limited=False,
            ),
        ],
    )


def test_empty_file_gets_empty_list(default_retort):
    gifts_file = default_retort.load({}, StarGiftsFile)
    assert gifts_file.star_gifts == []


def test_wrong_field_type_raises(default_retort):
    broken = {
        "star_gifts": [
            {
                "id": "not-an-int",
                "number": 1,
                "price": 10,
                "convert_price": 5,
                "available_amount": 1,
                "total_amount": 2,
                "is_limited": False,
            },
        ],
    }
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{StarGiftsFile.__module__}.StarGiftsFile'>",
            [
                with_trail(
                    AggregateLoadError(
                        "while loading iterable <class 'list'>",
                        [
                            with_trail(
                                AggregateLoadError(
                                    f"while loading model <class '{StarGiftData.__module__}.StarGiftData'>",
                                    [with_trail(TypeLoadError(int, "not-an-int"), ["id"])],
                                ),
                                [0],
                            ),
                        ],
                    ),
                    ["star_gifts"],
                ),
            ],
        ),
        lambda: default_retort.load(broken, StarGiftsFile),
    )
