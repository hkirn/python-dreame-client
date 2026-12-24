"""Data classes of the library and the conversion of raw robot values."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from . import codes
from .errors import NotSupportedError

_IDS = codes.PROPERTY_IDS

#: Name used in this module -> (siid, piid) of every property read for the status
PROPERTIES: dict[str, tuple[int, int]] = {
    "state": _IDS["STATE"],
    "error": _IDS["ERROR"],
    "battery": _IDS["BATTERY_LEVEL"],
    "charging": _IDS["CHARGING_STATUS"],
    "cleaning_time": _IDS["CLEANING_TIME"],
    "cleaned_area": _IDS["CLEANED_AREA"],
    "suction": _IDS["SUCTION_LEVEL"],
    "faults": _IDS["FAULTS"],
    "cleaning_mode": _IDS["CLEANING_MODE"],
    "station": _IDS["SELF_WASH_BASE_STATUS"],
    "room_settings": _IDS["CUSTOMIZED_CLEANING"],
    "switches": _IDS["AUTO_SWITCH_SETTINGS"],
    "wetness": _IDS["WETNESS_LEVEL"],
}

#: name -> ((siid, piid) of the percentage, (siid, piid) of the hours left)
CONSUMABLES: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "main_brush": (_IDS["MAIN_BRUSH_LEFT"], _IDS["MAIN_BRUSH_TIME_LEFT"]),
    "side_brush": (_IDS["SIDE_BRUSH_LEFT"], _IDS["SIDE_BRUSH_TIME_LEFT"]),
    "filter": (_IDS["FILTER_LEFT"], _IDS["FILTER_TIME_LEFT"]),
    "sensors": (_IDS["SENSOR_DIRTY_LEFT"], _IDS["SENSOR_DIRTY_TIME_LEFT"]),
    "mop_pad": (_IDS["MOP_PAD_LEFT"], _IDS["MOP_PAD_TIME_LEFT"]),
}

#: Cleaning mode in the lowest two bits of robots that lift their mop pads
_LIFTING_MODES = {0: "sweeping_and_mopping", 1: "mopping", 2: "sweeping", 3: "mopping_after_sweeping"}
#: Names for DreameCloud.set_cleaning_mode()
CLEANING_MODES = tuple(_LIFTING_MODES.values())
#: Names for DreameCloud.set_suction()
SUCTION_LEVELS = tuple(codes.SUCTION_LEVELS.values())
#: Name for DreameCloud.set_mop_humidity() -> value that is set (possible: 1 to 32)
_HUMIDITY_VALUES = {"slightly_dry": 5, "moist": 16, "wet": 27}
MOP_HUMIDITY_LEVELS = tuple(_HUMIDITY_VALUES)
#: Longest mop washing interval that the original allows together with "wet"
_WET_MAX_INTERVAL = 20
#: Values of SELF_CLEAN_FREQUENCY that this limit does not concern: by area, intelligent
_INTERVAL_FREE = (1, 4)
#: Numbers of warnings that the robot can be told to forget, as sent to the robot
_CLEARABLE = frozenset({20, 68, 70, 82, 84, 114, 117, 121, 123, 213, 214})
#: Firmware from which the station can be told what to do; an older one would wash the mops
_STATION_TASK_FIRMWARE = 1038


@dataclass(frozen=True)
class RequestInfo:
    """What happened to one request; contains no personal data and no secrets.

    Attributes:
        name: What was requested, e.g. "login", "get_properties" or "action 2.1".
        seconds: Time until the answer or the failure.
        result: E.g. "HTTP 200, code 0", "HTTP 200, code 0, robot code 0",
            "HTTP 200, code 0, no answer of the robot" or "ReadTimeout".
        attempt: 1 = first attempt, higher = repetition after a temporary failure.
    """

    name: str
    seconds: float
    result: str
    attempt: int


@dataclass(frozen=True)
class Session:
    """Tokens of a login. Contains secrets: store it readable for the user only.

    Attributes:
        access_token: Token sent with every request.
        refresh_token: Token to get new tokens without the password.
        expires_at: End of validity of the access token, Unix time in s.
        region: Region reported by the server or None.
        lang: Language reported by the server or None.
        country: Country reported by the server or None.
        tenant_id: Tenant reported by the server or None.
    """

    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    expires_at: float
    region: str | None = None
    lang: str | None = None
    country: str | None = None
    tenant_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return all fields for storing; restore with ``Session(**data)``."""
        return asdict(self)


@dataclass(frozen=True)
class Device:
    """A robot of the account.

    Attributes:
        id: Device id of the cloud (personal data).
        name: Name given by the user or the product name.
        model: Model id, e.g. "dreame.vacuum.r2469x".
        firmware: Firmware version or None.
        online: Whether the cloud reaches the robot, None = unknown.
        bind_domain: Server node that is responsible for the robot.
    """

    id: str
    name: str
    model: str
    firmware: str | None
    online: bool | None
    bind_domain: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Device:
        """Convert an entry of the device list.

        Args:
            data: Entry as sent by the server.

        Returns:
            The device.
        """
        model = data.get("model") or ""
        info = data.get("deviceInfo") or {}
        return cls(
            id=str(data["did"]),
            name=data.get("customName") or info.get("displayName") or model,
            model=model,
            firmware=data.get("ver"),
            online=data.get("online"),
            bind_domain=data.get("bindDomain") or "",
        )


@dataclass(frozen=True)
class Consumable:
    """Remaining life of a wearing part.

    Attributes:
        percent: Remaining life in % or None.
        hours: Remaining operating time in h or None.
    """

    percent: int | None
    hours: int | None


@dataclass(frozen=True)
class VacuumStatus:
    """Status of a robot. A value is None if the robot did not report it.

    Names come from ``codes.py``; numbers without a known name are shown as
    "unknown_<number>", so that nothing gets lost.

    Attributes:
        state: What the robot is doing, e.g. "sweeping".
        error_code: Number of the current error or warning, 0 = none.
        error: Its name or None if there is none.
        warning: Whether it is only a warning, e.g. a reminder to clean something.
        clearable: Whether DreameCloud.clear_warning() can confirm it.
        battery: Battery level in %.
        charging: "charging", "not_charging", "charging_completed", "return_to_charge".
        cleaning_mode: E.g. "sweeping"; None if the format of the model is not known.
        suction: Suction level, e.g. "standard".
        max_suction: Whether the robot ignores ``suction`` and uses its maximum.
        mop_humidity: "slightly_dry", "moist" or "wet"; None if the model stores it in a
            way the library does not know. It has no meaning in the mode "sweeping".
        wetness: The exact value behind it, 1 to 32.
        cleangenius: Whether CleanGenius is on; the robot then chooses mode and suction.
        room_settings: Whether the rooms have settings of their own, which replace mode
            and suction. They have no effect while CleanGenius is on.
        cleaned_area: Cleaned area in m² of the current cleaning. The robot keeps it for
            a while after the end and then resets it to 0.
        cleaning_time: Duration in min of the current cleaning, reset like cleaned_area.
        station: What the station does with the mops, e.g. "drying".
        consumables: Name of the wearing part -> remaining life.
        raw: "siid.piid" -> value exactly as sent by the robot.
    """

    state: str | None
    error_code: int | None
    error: str | None
    warning: bool
    clearable: bool
    battery: int | None
    charging: str | None
    cleaning_mode: str | None
    suction: str | None
    max_suction: bool | None
    mop_humidity: str | None
    wetness: int | None
    cleangenius: bool | None
    room_settings: bool | None
    cleaned_area: int | None
    cleaning_time: int | None
    station: str | None
    consumables: dict[str, Consumable]
    raw: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Return all fields as a JSON-compatible dict."""
        return asdict(self)


def status_keys(consumables: bool = True) -> list[tuple[int, int]]:
    """List the properties that are needed for a status.

    Args:
        consumables: Include the ones of the consumables.

    Returns:
        (siid, piid) pairs without duplicates.
    """
    return [*PROPERTIES.values(), *(consumable_keys() if consumables else ())]


def consumable_keys() -> list[tuple[int, int]]:
    """List the properties of the consumables as (siid, piid) pairs."""
    return [key for pair in CONSUMABLES.values() for key in pair]


def parse_consumables(values: dict[tuple[int, int], Any]) -> dict[str, Consumable]:
    """Convert raw property values into the state of the consumables.

    Args:
        values: (siid, piid) -> value; missing entries were not reported.

    Returns:
        Name -> state, only for the consumables the robot has reported.
    """
    return {
        name: Consumable(values.get(percent), values.get(hours))
        for name, (percent, hours) in CONSUMABLES.items()
        if values.get(percent) is not None or values.get(hours) is not None
    }


def _name(names: dict[int, str], value: Any) -> str | None:
    """Translate a number into its name.

    Args:
        names: Table from ``codes.py``.
        value: Number sent by the robot or None.

    Returns:
        Name, "unknown_<value>" without an entry, None without a value.
    """
    if value is None:
        return None
    return names.get(value, f"unknown_{value}")


def _code(model: str) -> str:
    """Return the part of a model id that the tables in ``codes.py`` use.

    Args:
        model: Model id, e.g. "dreame.vacuum.r2469x".

    Returns:
        E.g. "r2469x"; "" for other manufacturers, whose robots were never checked.
    """
    return model[len("dreame.vacuum."):] if model.startswith("dreame.vacuum.") else ""


def cleaning_modes(model: str) -> tuple[str, ...]:
    """List the modes that DreameCloud.set_cleaning_mode() accepts for a model.

    Args:
        model: Model id of the robot.

    Returns:
        Names from CLEANING_MODES; empty if the model stores the mode in a way the
        library does not know.
    """
    if _code(model) not in codes.MODEL_FEATURES["MOP_PAD_LIFTING"]:
        return ()
    after = _code(model) in codes.MODEL_FEATURES["MOPPING_AFTER_SWEEPING"]
    return tuple(m for m in CLEANING_MODES if after or m != "mopping_after_sweeping")


def cleaning_mode_value(model: str, current: Any, mode: str) -> int:
    """Put a cleaning mode into the packed value of the robot.

    Args:
        model: Model id of the robot.
        current: Value of CLEANING_MODE that was just read. Its other bits hold settings
            of the mop washing and stay as they are.
        mode: Name from CLEANING_MODES.

    Returns:
        New value of CLEANING_MODE.

    Raises:
        ValueError: Unknown name.
        NotSupportedError: The model does not have this mode or its format is not known,
            or there is no value.
    """
    if mode not in CLEANING_MODES:
        raise ValueError(f"unknown cleaning mode {mode!r}")
    if mode not in cleaning_modes(model):
        raise NotSupportedError(f"{model} cannot be set to {mode}")
    if type(current) is not int:
        raise NotSupportedError("the robot did not report its cleaning mode")
    return current & ~3 | next(n for n, name in _LIFTING_MODES.items() if name == mode)


def mop_humidity_levels(model: str) -> tuple[str, ...]:
    """List the names that DreameCloud.set_mop_humidity() accepts for a model.

    Args:
        model: Model id of the robot.

    Returns:
        MOP_HUMIDITY_LEVELS; empty if the model stores the humidity in a way the
        library does not know.
    """
    known = _code(model) in codes.MODEL_FEATURES["WETNESS_LEVEL"]
    return MOP_HUMIDITY_LEVELS if known else ()


def _humidity(value: int) -> str:
    """Name a mop humidity.

    Args:
        value: 1 to 32.
    """
    return "slightly_dry" if value < 6 else "wet" if value > 26 else "moist"


def wetness_value(model: str, level: str) -> int:
    """Convert the name of a mop humidity.

    Args:
        model: Model id of the robot.
        level: Name from MOP_HUMIDITY_LEVELS.

    Returns:
        Value of WETNESS_LEVEL.

    Raises:
        ValueError: Unknown name.
        NotSupportedError: The model stores it in a way the library does not know.
    """
    if level not in MOP_HUMIDITY_LEVELS:
        raise ValueError(f"unknown mop humidity {level!r}")
    if level not in mop_humidity_levels(model):
        raise NotSupportedError(f"the mop humidity of {model} cannot be set")
    return _HUMIDITY_VALUES[level]


def check_wet(cleaning_mode: Any, settings: Any) -> None:
    """Check whether the mops are washed often enough for the humidity "wet".

    The original shortens the interval in this case. The library does not change a
    setting that nobody asked for.

    Args:
        cleaning_mode: Value of CLEANING_MODE, which holds the interval in bits 8-15.
        settings: Value of AUTO_SWITCH_SETTINGS.

    Raises:
        NotSupportedError: The interval is too long or was not reported.
    """
    if type(cleaning_mode) is not int:
        raise NotSupportedError("the robot did not report its mop washing interval")
    interval = cleaning_mode >> 8 & 0xFF
    kind = switches(settings).get(codes.SWITCH_KEYS["SELF_CLEAN_FREQUENCY"])
    if interval > _WET_MAX_INTERVAL and kind not in _INTERVAL_FREE:
        raise NotSupportedError(
            f"wet needs a mop washing interval of at most {_WET_MAX_INTERVAL}, it is {interval}")


def _firmware_number(device: Device) -> int | None:
    """Return the number at the end of the firmware version, e.g. 1642.

    Args:
        device: The robot.

    Returns:
        None if it is unknown.
    """
    number = (device.firmware or "").rpartition("_")[2]
    return int(number) if number.isdecimal() else None


def has_station_tasks(device: Device) -> bool:
    """Tell whether the station understands different tasks; unknown = yes.

    Older ones only know "wash the mops".

    Args:
        device: The robot.
    """
    number = _firmware_number(device)
    return number is None or number >= _STATION_TASK_FIRMWARE


def can_clean_station(device: Device) -> bool:
    """Tell whether DreameCloud.start_station_cleaning() works with a robot.

    Args:
        device: The robot.

    Returns:
        False also if its firmware is too old or unknown.
    """
    return (_code(device.model) in codes.MODEL_FEATURES["STATION_CLEANING"]
            and _firmware_number(device) is not None and has_station_tasks(device))


def warning_value(model: str, error_code: int | None) -> int | None:
    """Convert the number of a warning for DreameCloud.clear_warning().

    Args:
        model: Model id of the robot.
        error_code: VacuumStatus.error_code.

    Returns:
        Number as the robot counts it, None if the robot cannot be told to forget it.
    """
    if error_code not in codes.WARNINGS:
        return None
    if _code(model) in codes.MODEL_FEATURES["LEGACY_WARNINGS"]:
        error_code = {85: 84}.get(error_code, error_code)      # see _error_code()
    return error_code if error_code in _CLEARABLE else None


def switches(value: Any) -> dict[str, Any]:
    """Decode the property AUTO_SWITCH_SETTINGS.

    Args:
        value: JSON text of the robot, a list of ``{"k": key, "v": value}`` or a single
            one; anything else counts as not reported.

    Returns:
        Key (see codes.SWITCH_KEYS) -> value.
    """
    try:
        items = json.loads(value)
        return {i["k"]: i["v"] for i in (items if isinstance(items, list) else [items])}
    except (KeyError, TypeError, ValueError):
        return {}


def _error_code(values: dict[tuple[int, int], Any], model: str, charging: bool) -> int | None:
    """Determine the current error.

    Args:
        values: Raw values of the robot.
        model: Model id of the robot.
        charging: Whether the robot is on the charger.

    Returns:
        Error number, 0 = none, None = not reported.
    """
    ignored = codes.IGNORED_WARNINGS.get(_code(model), [])
    code = values.get(PROPERTIES["error"])
    numbers = [n.strip() for n in str(values.get(PROPERTIES["faults"]) or "").split(",")]
    faults = [int(n) for n in numbers if n.isdigit() and int(n) not in (0, *ignored)]
    if faults:
        code = faults[0]
    if code in ignored:
        return 0
    if _code(model) in codes.MODEL_FEATURES["LEGACY_WARNINGS"]:
        code = {84: 85, 85: 86}.get(code, code)     # numbered differently
    if code == 68 and values.get(PROPERTIES["station"]) is not None:
        code = 0                       # "remove mop" has no meaning with a washing station
    if code in (84, 122) or (code == 20 and charging):  # placeholders / low while charging
        code = 0
    return code


def parse_status(model: str, values: dict[tuple[int, int], Any]) -> VacuumStatus:
    """Convert raw property values into a status.

    Args:
        model: Model id of the robot.
        values: (siid, piid) -> value; missing entries were not reported.

    Returns:
        The status.
    """
    raw = {name: values.get(key) for name, key in PROPERTIES.items()}

    charging = _name(codes.CHARGING, raw["charging"])
    if charging == "charging" and raw["battery"] == 100:
        # the robot keeps reporting "charging" although the battery is full
        charging = "charging_completed"

    mode = None
    if cleaning_modes(model) and isinstance(raw["cleaning_mode"], int):
        # packed: bits 0-1 mode, bits 8-15 mop washing interval, bits 16+ mop humidity
        mode = _LIFTING_MODES[raw["cleaning_mode"] & 3]

    wetness = raw["wetness"] if mop_humidity_levels(model) else None
    if type(wetness) is not int or wetness < 1:
        wetness = None

    switch = {name: switches(raw["switches"]).get(key) for name, key in codes.SWITCH_KEYS.items()}
    genius, maximum = switch["CLEANGENIUS"], switch["MAX_SUCTION_POWER"]
    rooms = raw["room_settings"]

    error_code = _error_code(values, model, charging in ("charging", "charging_completed"))
    return VacuumStatus(
        state=_name(codes.STATES, raw["state"]),
        error_code=error_code,
        error=_name(codes.ERRORS, error_code) if error_code else None,
        warning=error_code in codes.WARNINGS,
        clearable=warning_value(model, error_code) is not None,
        battery=raw["battery"],
        charging=charging,
        cleaning_mode=mode,
        suction=_name(codes.SUCTION_LEVELS, raw["suction"]),
        max_suction=None if maximum is None else maximum == 1,
        mop_humidity=None if wetness is None else _humidity(wetness),
        wetness=wetness,
        cleangenius=genius > 0 if isinstance(genius, int) else None,
        room_settings=None if rooms is None else bool(rooms),
        cleaned_area=raw["cleaned_area"],
        cleaning_time=raw["cleaning_time"],
        station=_name(codes.STATION_STATES, raw["station"]),
        consumables=parse_consumables(values),
        raw={f"{s}.{p}": value for (s, p), value in sorted(values.items())},
    )
