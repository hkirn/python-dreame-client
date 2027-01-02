"""Data classes of the library and the conversion of raw robot values."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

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
    "detergent": _IDS["DETERGENT_STATUS"],
    "task": _IDS["TASK_STATUS"],
}

#: Properties needed to clean single rooms, see rooms_value()
ROOM_KEYS = tuple(_IDS[name] for name in (
    "SUCTION_LEVEL", "WATER_VOLUME", "WETNESS_LEVEL", "CLEANING_MODE", "SELF_WASH_BASE_STATUS",
    "CUSTOMIZED_CLEANING"))
#: How often a room can be cleaned in one go at most
MAX_REPEAT = 3

#: name -> ((siid, piid) of the percentage, (siid, piid) of the hours left)
CONSUMABLES: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "main_brush": (_IDS["MAIN_BRUSH_LEFT"], _IDS["MAIN_BRUSH_TIME_LEFT"]),
    "side_brush": (_IDS["SIDE_BRUSH_LEFT"], _IDS["SIDE_BRUSH_TIME_LEFT"]),
    "filter": (_IDS["FILTER_LEFT"], _IDS["FILTER_TIME_LEFT"]),
    "sensors": (_IDS["SENSOR_DIRTY_LEFT"], _IDS["SENSOR_DIRTY_TIME_LEFT"]),
    "mop_pad": (_IDS["MOP_PAD_LEFT"], _IDS["MOP_PAD_TIME_LEFT"]),
}

#: VacuumStatus.task -> names in codes.TASK_STATES, without the endings for the kinds of pauses
_TASKS = {
    "none": ("completed", "docking_paused"),
    "complete": ("auto_cleaning", "map_cleaning", "mopping", "auto_mopping", "auto_docking",
                 "custom_cleaning"),
    "rooms": ("segment_cleaning", "segment_mopping", "segment_docking", "area_cleaning"),
    "zones": ("zone_cleaning", "zone_mopping", "zone_docking"),
    "spots": ("spot_cleaning",),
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
#: What decides when the mops are washed during a cleaning -> (shortest, longest interval);
#: "area" in m², "time" in min, "room" = after every room
_WASH_LIMITS = {"area": (10, 35), "time": (10, 50), "room": (0, 0)}
MOP_WASH_KINDS = tuple(_WASH_LIMITS)
#: Names for DreameCloud.start_station_task() -> parameter of START_WASHING, None = other action
STATION_TASKS = {"empty": None, "wash": "2,1", "dry": "3,1", "stop_drying": "3,0"}
#: States of a robot that rests in its station, and what the station may do meanwhile
_RESTING = {"idle", "charging", "charging_completed", "smart_charging", "drying"}
_STATION_FREE = {"idle", "drying"}
#: Values of WATER_TANK with mops attached
_MOP_ATTACHED = (1, 2, 3, 10)
#: Properties that decide what the station can do now
STATION_KEYS = [_IDS[name] for name in (
    "STATE", "ERROR", "FAULTS", "CHARGING_STATUS", "SELF_WASH_BASE_STATUS", "TASK_STATUS",
    "WATER_TANK", "DUST_COLLECTION", "AUTO_EMPTY_STATUS")]
#: name of a wearing part -> action that sets its counter back
RESET_ACTIONS = {"main_brush": "RESET_MAIN_BRUSH", "side_brush": "RESET_SIDE_BRUSH",
                 "filter": "RESET_FILTER", "sensors": "RESET_SENSOR", "mop_pad": "RESET_MOP_PAD"}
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
        owner: User id of the owner (personal data), needed for the history; "" = unknown.
    """

    id: str
    name: str
    model: str
    firmware: str | None
    online: bool | None
    bind_domain: str
    owner: str = field(default="", repr=False)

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
            owner=str(data.get("masterUid") or ""),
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
        mop_wash_kind: What decides when the mops are washed during a cleaning: "area",
            "time", "room" or "intelligent"; None if the library does not know it.
        mop_wash_interval: Interval in m² ("area") or min ("time"), otherwise None.
        cleangenius: Whether CleanGenius is on; the robot then chooses mode and suction.
        room_settings: Whether the rooms have settings of their own, which replace mode
            and suction. They have no effect while CleanGenius is on.
        cleaned_area: Cleaned area in m² of the current cleaning. The robot keeps it for
            a while after the end and then resets it to 0.
        cleaning_time: Duration in min of the current cleaning, reset like cleaned_area.
        station: What the station does with the mops, e.g. "drying".
        task: What the robot has been told to do: "none", "complete" (clean everything),
            "rooms", "zones", "spots" or "other". It stays during a pause and while the mops
            are washed in between.
        detergent: "installed", "low_detergent" (refill it soon; the robot reports no error
            for this) or "disabled"; None if the station of the model has none.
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
    mop_wash_kind: str | None
    mop_wash_interval: int | None
    cleangenius: bool | None
    room_settings: bool | None
    cleaned_area: int | None
    cleaning_time: int | None
    station: str | None
    task: str | None
    detergent: str | None
    consumables: dict[str, Consumable]
    raw: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Return all fields as a JSON-compatible dict."""
        return asdict(self)


@dataclass(frozen=True)
class Cleaning:
    """A finished cleaning from the history. A value is None if it was not recorded.

    Attributes:
        start: Start, Unix time in s.
        minutes: Duration in min.
        area: Cleaned area in m².
        kind: What was cleaned, e.g. "cleaning" (everything), "segment_cleaning" (rooms),
            "zone_cleaning" or "spot_cleaning".
        result: "completed", "interrupted", "manually_ended" or "failed".
        reason: Why it was interrupted, e.g. "robot_is_stuck_on_step".
        method: "default_mode", "customized_cleaning" (settings per room; models with
            CleanGenius do not record it reliably, they get "default_mode") or "cleangenius".
        suction: Suction level, e.g. "standard".
        mop: Whether mops were attached.
        missed: Ids of the rooms the robot did not reach -> why, e.g. "blocked_by_door". The
            names of the rooms are in the map of the cleaning.
        file: Name of the map file in the cloud with its key (personal data) or None; see
            DreameCloud.get_cleaning_map().
        raw: "siid.piid" -> value as recorded, without the names of map file and map.
    """

    start: int
    minutes: int | None
    area: int | None
    kind: str | None
    result: str | None
    reason: str | None
    method: str | None
    suction: str | None
    mop: bool | None
    file: str | None = field(repr=False)
    raw: dict[str, Any] = field(repr=False)
    missed: dict[int, str] = field(default_factory=dict)


def missed_rooms(value: Any) -> dict[int, str]:
    """Read which rooms the robot did not reach.

    Args:
        value: List of ``[room, reason, ...]``, also as JSON text, or None.

    Returns:
        Room id -> reason. Entries with an unknown reason are left out as in the original; the
        r2469x records some with 0, their meaning is not known.
    """
    try:
        entries = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {}
    return {entry[0]: codes.MISS_REASONS[entry[1]]
            for entry in (entries if isinstance(entries, list) else [])
            if isinstance(entry, list) and len(entry) > 1
            and type(entry[0]) is int and type(entry[1]) is int and entry[1] in codes.MISS_REASONS}


def parse_cleaning(model: str, text: Any) -> Cleaning | None:
    """Convert an entry of the history.

    Args:
        model: Model id of the robot.
        text: JSON text of the cloud, a list of ``{"piid": id, "value": value}``.

    Returns:
        None if it is not usable or has no start time.
    """
    try:
        items = json.loads(text) if isinstance(text, str) else text
        siid = _IDS["STATUS"][0]
        found = {(siid, i["piid"]): i["value"] if "value" in i else i.get("val") for i in items}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None

    def get(name: str, kind: type = int) -> Any:
        """Return a value if it has the expected type.

        Args:
            name: Name from codes.PROPERTY_IDS.
            kind: Expected type.
        """
        value = found.get(_IDS[name])
        return value if isinstance(value, kind) else None

    start = get("CLEANING_START_TIME")
    if not start or start < 0:
        return None
    try:
        details = json.loads(get("CLEANING_PROPERTIES", str) or "{}")
        ended = details.get("abnormal_end")
        reason = (json.loads(ended) if isinstance(ended, str) else ended or [0])[0]
        method = details.get("cmc")
        missed = missed_rooms(details.get("area_clean_detail"))
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        reason, method, missed = None, None, {}
    if method == 1 and _code(model) in codes.MODEL_FEATURES["CLEANGENIUS"]:
        method = 0          # these models always record "customized", also for normal cleanings
    tank = get("WATER_TANK")
    private = (_IDS["CLEAN_LOG_FILE_NAME"], _IDS["MAP_NAME"])
    return Cleaning(
        start=start,
        minutes=get("CLEANING_TIME"),
        area=get("CLEANED_AREA"),
        kind=_name(codes.ACTIVITIES, get("STATUS")),
        result=_name(codes.CLEANING_RESULTS, get("CLEAN_LOG_STATUS")),
        reason=_name(codes.INTERRUPT_REASONS, reason) if type(reason) is int and reason else None,
        method=_name(codes.CLEANUP_METHODS, method) if type(method) is int else None,
        suction=_name(codes.SUCTION_LEVELS, get("SUCTION_LEVEL")),
        mop=None if tank is None else tank in _MOP_ATTACHED,
        file=get("CLEAN_LOG_FILE_NAME", str) or None,
        raw={f"{s}.{p}": value for (s, p), value in sorted(found.items())
             if (s, p) not in private},
        missed=missed,
    )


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


def rooms_value(
    model: str, values: dict[tuple[int, int], Any], rooms: Iterable[int], repeat: int
) -> str:
    """Build the parameter for cleaning single rooms with the current settings.

    Args:
        model: Model id of the robot.
        values: Current values of ROOM_KEYS; missing entries were not reported.
        rooms: Room.id of the rooms in the order of the cleaning.
        repeat: How often each room is cleaned, 1 to MAX_REPEAT.

    Returns:
        JSON for CLEANING_PROPERTIES.

    Raises:
        ValueError: No room, a room twice or a wrong number.
        NotSupportedError: The robot did not report its settings in a known way.
    """
    rooms = list(rooms)
    if not rooms or len(set(rooms)) != len(rooms):
        raise ValueError("choose at least one room, each only once")
    if any(type(room) is not int or not 0 < room < 254 for room in rooms):
        raise ValueError("a room is given by its id from the map")
    if type(repeat) is not int or not 1 <= repeat <= MAX_REPEAT:
        raise ValueError(f"a room can be cleaned 1 to {MAX_REPEAT} times")
    suction = values.get(_IDS["SUCTION_LEVEL"])
    if values.get(_IDS["SELF_WASH_BASE_STATUS"]) is None:
        water = values.get(_IDS["WATER_VOLUME"])
    elif mop_humidity_levels(model):
        wetness = values.get(_IDS["WETNESS_LEVEL"])
        name = _humidity(wetness) if type(wetness) is int and wetness > 0 else "moist"
        water = MOP_HUMIDITY_LEVELS.index(name) + 1
    else:
        # packed, see parse_status()
        mode = values.get(_IDS["CLEANING_MODE"])
        water = mode >> 16 if type(mode) is int else None
        if water not in (1, 2, 3):
            water = None
    if type(suction) is not int or type(water) is not int:
        raise NotSupportedError("the robot did not report suction level and mop humidity")
    # newer robots need the same order number for all rooms
    ordered = values.get(_IDS["CUSTOMIZED_CLEANING"]) is None
    return json.dumps({"selects": [[room, repeat, suction, water, number if ordered else 1]
                                   for number, room in enumerate(rooms, 1)]},
                      separators=(",", ":"))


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


def mop_wash_limits(model: str, kind: str, wetness: int | None = None) -> tuple[int, int]:
    """Return the intervals that DreameCloud.set_mop_washing() accepts.

    Args:
        model: Model id of the robot.
        kind: Name from MOP_WASH_KINDS.
        wetness: VacuumStatus.wetness; wet mops have to be washed more often.

    Returns:
        (shortest, longest) in m² or min; (0, 0) for "room", which has no interval.

    Raises:
        ValueError: Unknown name.
        NotSupportedError: The model works in a way the library does not know.
    """
    if kind not in MOP_WASH_KINDS:
        raise ValueError(f"unknown kind of mop washing {kind!r}")
    if not can_set_mop_washing(model):
        raise NotSupportedError(f"the mop washing of {model} cannot be set")
    low, high = _WASH_LIMITS[kind]
    if type(wetness) is int and _humidity(wetness) == "wet":
        high = min(high, _WET_MAX_INTERVAL)
    return low, high


def can_set_mop_washing(model: str) -> bool:
    """Tell whether DreameCloud.set_mop_washing() works with a model.

    Args:
        model: Model id of the robot.
    """
    return all(_code(model) in codes.MODEL_FEATURES[feature]
               for feature in ("MOP_WASH_FREQUENCY", "WETNESS_LEVEL", "MOP_PAD_LIFTING"))


def wash_kind_number(kind: str) -> int:
    """Convert a name from MOP_WASH_KINDS into the value of the robot.

    Args:
        kind: The name.
    """
    return next(n for n, name in codes.MOP_WASH_KINDS.items() if name == f"by_{kind}")


def interval_value(current: Any, interval: int) -> int:
    """Put the mop washing interval into the packed value of the robot.

    Args:
        current: Value of CLEANING_MODE that was just read; its other bits stay as they are.
        interval: 0 to 255.

    Returns:
        New value of CLEANING_MODE.

    Raises:
        NotSupportedError: There is no value.
    """
    if type(current) is not int:
        raise NotSupportedError("the robot did not report its mop washing interval")
    return current & ~0xFF00 | interval << 8


def station_tasks(model: str, values: dict[tuple[int, int], Any]) -> tuple[str, ...]:
    """Tell what the station can do now. Stricter than the original: only while the robot
    rests in the station without a task, so that it never has to drive.

    Args:
        model: Model id of the robot.
        values: (siid, piid) -> value for STATION_KEYS.

    Returns:
        Names from STATION_TASKS.
    """
    get = {name: values.get(_IDS[name]) for name in (
        "TASK_STATUS", "WATER_TANK", "DUST_COLLECTION", "AUTO_EMPTY_STATUS")}
    station = _name(codes.STATION_STATES, values.get(_IDS["SELF_WASH_BASE_STATUS"]))
    charging = _name(codes.CHARGING, values.get(_IDS["CHARGING_STATUS"]))
    if (_name(codes.STATES, values.get(_IDS["STATE"])) not in _RESTING
            or charging not in ("charging", "charging_completed")
            or get["TASK_STATUS"] != 0 or get["AUTO_EMPTY_STATUS"] in (1, 3)
            or station not in (None, *_STATION_FREE)):
        return ()
    tasks = []
    if get["DUST_COLLECTION"] == 1 and _code(model) in codes.MODEL_FEATURES["AUTO_EMPTYING"]:
        tasks.append("empty")
    if station and _code(model) and _code(model) not in codes.MODEL_FEATURES["WASHLESS_BASE"]:
        error = _error_code(values, model, True)
        mop = get["WATER_TANK"] in _MOP_ATTACHED
        if mop and (not error or error in codes.WARNINGS):
            tasks.append("wash")
        if station == "drying":
            tasks.append("stop_drying")
        elif mop:
            tasks.append("dry")
    return tuple(tasks)


def station_task_started(task: str, values: dict[tuple[int, int], Any]) -> bool:
    """Tell whether the robot reports that a task of the station has begun.

    Args:
        task: Name from STATION_TASKS.
        values: (siid, piid) -> value for STATION_KEYS.

    Raises:
        ValueError: Unknown name.
    """
    station = _name(codes.STATION_STATES, values.get(_IDS["SELF_WASH_BASE_STATUS"]))
    if task == "empty":
        # the state of the robot stays the same, e.g. "drying"
        return values.get(_IDS["AUTO_EMPTY_STATUS"]) == 1
    if task == "wash":
        return station in ("washing", "clean_add_water")
    if task == "dry":
        return station == "drying"
    if task == "stop_drying":
        return station not in (None, "drying")
    raise ValueError(f"unknown task of the station {task!r}")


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
    legacy = _code(model) in codes.MODEL_FEATURES["LEGACY_WARNINGS"]
    washes = (values.get(PROPERTIES["station"]) is not None
              and _code(model) not in codes.MODEL_FEATURES["WASHLESS_BASE"])

    def relevant(code: int) -> int:
        """Translate a number of the robot.

        Args:
            code: Number as reported.

        Returns:
            Number in codes.ERRORS, 0 = has no meaning for this robot.
        """
        if code in ignored:
            return 0
        if legacy:
            code = {84: 85, 85: 86}.get(code, code)     # numbered differently
        if code == 68 and washes:           # "remove mop" with a station that washes them
            return 0
        if code in (84, 122) or (code == 20 and charging):  # placeholders / low while charging
            return 0
        return code

    # each one is checked, so that a number without meaning does not hide the next one
    for number in str(values.get(PROPERTIES["faults"]) or "").split(","):
        if number.strip().isdigit() and (fault := relevant(int(number))):
            return fault
    code = values.get(PROPERTIES["error"])
    return None if code is None else relevant(code)


def _task(value: Any) -> str | None:
    """Name the kind of a task.

    Args:
        value: Value of TASK_STATUS or None.
    """
    if type(value) is not int:
        return None
    name = codes.TASK_STATES.get(value, "")
    short = name.removesuffix("_paused").removesuffix("_washing")
    return next((kind for kind, names in _TASKS.items() if name in names or short in names), "other")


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

    wash_kind = interval = None
    if can_set_mop_washing(model) and type(raw["cleaning_mode"]) is int:
        wash_kind = codes.MOP_WASH_KINDS.get(switch["SELF_CLEAN_FREQUENCY"], "").removeprefix("by_")
        wash_kind = wash_kind or None
        if wash_kind in ("area", "time"):
            interval = raw["cleaning_mode"] >> 8 & 0xFF or None

    detergent = None
    if _code(model) in codes.MODEL_FEATURES["DETERGENT"]:
        detergent = _name(codes.DETERGENT_STATES, raw["detergent"])
        if detergent == "not_supported":
            detergent = None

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
        mop_wash_kind=wash_kind,
        mop_wash_interval=interval,
        cleangenius=genius > 0 if isinstance(genius, int) else None,
        room_settings=None if rooms is None else bool(rooms),
        cleaned_area=raw["cleaned_area"],
        cleaning_time=raw["cleaning_time"],
        station=_name(codes.STATION_STATES, raw["station"]),
        task=_task(raw["task"]),
        detergent=detergent,
        consumables=parse_consumables(values),
        raw={f"{s}.{p}": value for (s, p), value in sorted(values.items())},
    )
