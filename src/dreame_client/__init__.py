"""Unofficial client for Dreame robot vacuums in the Dreamehome cloud."""

from .client import DreameCloud
from .errors import (
    AuthError,
    CommandError,
    DeviceUnavailableError,
    DreameError,
    NoAnswerError,
    NoConnectionError,
    NotConfirmedError,
    NotSupportedError,
    RateLimitedError,
    RequestError,
    ServerError,
)
from .map import FLOOR, OUTSIDE, WALL, Position, Room, Track, VacuumMap
from .models import (
    CLEANING_MODES,
    MAX_REPEAT,
    MOP_HUMIDITY_LEVELS,
    MOP_WASH_KINDS,
    STATION_TASKS,
    SUCTION_LEVELS,
    Cleaning,
    Consumable,
    Device,
    RequestInfo,
    Session,
    VacuumStatus,
    can_clean_station,
    can_set_mop_washing,
    cleaning_modes,
    mop_humidity_levels,
    mop_wash_limits,
)

__version__ = "0.12.0"

__all__ = [
    "FLOOR", "OUTSIDE", "WALL", "Position", "Room", "Track", "VacuumMap",
    "CLEANING_MODES", "MAX_REPEAT", "MOP_HUMIDITY_LEVELS", "MOP_WASH_KINDS", "STATION_TASKS", "SUCTION_LEVELS",
    "AuthError", "Cleaning", "CommandError", "Consumable", "Device",
    "DeviceUnavailableError", "DreameCloud", "DreameError", "NoAnswerError",
    "NoConnectionError",
    "NotConfirmedError", "NotSupportedError", "RateLimitedError", "RequestError", "RequestInfo", "ServerError",
    "Session", "VacuumStatus", "can_clean_station", "can_set_mop_washing", "cleaning_modes",
    "mop_humidity_levels", "mop_wash_limits",
]
