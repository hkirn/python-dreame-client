"""Unofficial client for Dreame robot vacuums in the Dreamehome cloud."""

from .client import DreameCloud
from .errors import (
    AuthError,
    CommandError,
    DeviceUnavailableError,
    DreameError,
    NoConnectionError,
    NotConfirmedError,
    RateLimitedError,
    RequestError,
    ServerError,
)
from .models import Consumable, Device, Session, VacuumStatus

__version__ = "0.2.0"

__all__ = [
    "AuthError", "CommandError", "Consumable", "Device", "DeviceUnavailableError", "DreameCloud",
    "DreameError", "NoConnectionError", "NotConfirmedError", "RateLimitedError", "RequestError", "ServerError", "Session",
    "VacuumStatus",
]
