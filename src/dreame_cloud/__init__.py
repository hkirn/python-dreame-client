"""Unofficial client for Dreame robot vacuums in the Dreamehome cloud."""

from .client import DreameCloud
from .errors import (
    AuthError,
    DeviceUnavailableError,
    DreameError,
    NoConnectionError,
    RateLimitedError,
    RequestError,
    ServerError,
)
from .models import Consumable, Device, Session, VacuumStatus

__version__ = "0.1.0"

__all__ = [
    "AuthError", "Consumable", "Device", "DeviceUnavailableError", "DreameCloud", "DreameError",
    "NoConnectionError", "RateLimitedError", "RequestError", "ServerError", "Session",
    "VacuumStatus",
]
