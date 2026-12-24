"""Unofficial client for Dreame robot vacuums in the Dreamehome cloud."""

from .client import DreameCloud
from .errors import (
    AuthError,
    CommandError,
    DeviceUnavailableError,
    DreameError,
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
    MOP_HUMIDITY_LEVELS,
    SUCTION_LEVELS,
    Consumable,
    Device,
    RequestInfo,
    Session,
    VacuumStatus,
    can_clean_station,
    cleaning_modes,
    mop_humidity_levels,
)

__version__ = "0.8.0"

__all__ = [
    "FLOOR", "OUTSIDE", "WALL", "Position", "Room", "Track", "VacuumMap",
    "CLEANING_MODES", "MOP_HUMIDITY_LEVELS", "SUCTION_LEVELS", "AuthError", "CommandError", "Consumable", "Device",
    "DeviceUnavailableError", "DreameCloud", "DreameError", "NoConnectionError",
    "NotConfirmedError", "NotSupportedError", "RateLimitedError", "RequestError", "RequestInfo", "ServerError",
    "Session", "VacuumStatus", "can_clean_station", "cleaning_modes", "mop_humidity_levels",
]
