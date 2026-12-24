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
from .models import (
    CLEANING_MODES,
    SUCTION_LEVELS,
    Consumable,
    Device,
    RequestInfo,
    Session,
    VacuumStatus,
    cleaning_modes,
)

__version__ = "0.5.0"

__all__ = [
    "CLEANING_MODES", "SUCTION_LEVELS", "AuthError", "CommandError", "Consumable", "Device",
    "DeviceUnavailableError", "DreameCloud", "DreameError", "NoConnectionError",
    "NotConfirmedError", "NotSupportedError", "RateLimitedError", "RequestError", "RequestInfo", "ServerError",
    "Session", "VacuumStatus", "cleaning_modes",
]
