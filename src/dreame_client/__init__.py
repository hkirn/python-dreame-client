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
from .models import CLEANING_MODES, SUCTION_LEVELS, Consumable, Device, Session, VacuumStatus

__version__ = "0.3.0"

__all__ = [
    "CLEANING_MODES", "SUCTION_LEVELS", "AuthError", "CommandError", "Consumable", "Device",
    "DeviceUnavailableError", "DreameCloud", "DreameError", "NoConnectionError",
    "NotConfirmedError", "NotSupportedError", "RateLimitedError", "RequestError", "ServerError",
    "Session", "VacuumStatus",
]
