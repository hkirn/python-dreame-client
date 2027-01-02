"""Commands ``dreame-status``, ``dreame-map``, ``dreame-history`` and ``dreame-control``."""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import getpass
import json
import os
import pathlib
import re
import sys
import tempfile
import time
from typing import Any, Awaitable, Callable

from .client import DreameCloud
from .errors import AuthError, DreameError, NotConfirmedError
from .map import Room, VacuumMap
from .models import (
    CLEANING_MODES,
    MAX_REPEAT,
    MOP_HUMIDITY_LEVELS,
    RESET_ACTIONS,
    SUCTION_LEVELS,
    Cleaning,
    Device,
    Session,
    VacuumStatus,
)


def session_file() -> pathlib.Path:
    """Return the path of the saved login."""
    base = os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config"
    return pathlib.Path(base) / "dreame-client" / "session.json"


def save_login(username: str, region: str, session: Session) -> None:
    """Save the tokens (not the password), readable for the user only.

    Args:
        username: Account name.
        region: Server region.
        session: Session to save.
    """
    path = session_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # mkstemp creates the file with mode 0600; the rename makes the change atomic
    handle, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"username": username, "region": region, "session": session.to_dict()}, file)
        os.replace(temp, path)
    except BaseException:
        pathlib.Path(temp).unlink(missing_ok=True)
        raise


def load_login() -> tuple[str, str, Session] | None:
    """Read the saved login.

    Returns:
        (username, region, session) or None if there is none or it is damaged.
    """
    try:
        data = json.loads(session_file().read_text(encoding="utf-8"))
        return data["username"], data["region"], Session(**data["session"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _washing(status: VacuumStatus) -> str | None:
    """Describe how often the mops are washed, in the form of the setting "mop-washing".

    Args:
        status: Status of the robot.

    Returns:
        E.g. "area:15" or "room"; None if it is not known.
    """
    interval = status.mop_wash_interval
    return status.mop_wash_kind and status.mop_wash_kind + (f":{interval}" if interval else "")


def _text(device: Device, status: VacuumStatus | None) -> str:
    """Format a robot for the terminal.

    Args:
        device: The robot.
        status: Its status or None if it could not be read.

    Returns:
        Text with several lines.
    """
    lines = [f"{device.name} ({device.model}, firmware {device.firmware or '?'})"]
    if status is None:
        return lines[0] + "\n  not reachable"

    def words(name: str | None) -> str | None:
        """Make a value name readable.

        Args:
            name: Name with underscores or None.
        """
        return name.replace("_", " ") if name else None

    def unit(value: Any, text: str) -> str | None:
        """Append a unit.

        Args:
            value: Number or None.
            text: Unit.
        """
        return None if value is None else f"{value} {text}"

    error = f"{words(status.error)} ({status.error_code})" if status.error else "none"
    mode = words(status.cleaning_mode)
    if mode is None and "4.23" in status.raw:
        mode = f"raw value {status.raw['4.23']}"
    rows = [
        ("State", words(status.state)),
        ("Warning" if status.warning else "Error", None if status.error_code is None else error),
        ("Battery", unit(status.battery, "%")),
        ("Charging", words(status.charging)),
        ("Cleaning mode", mode),
        ("Suction", "maximum" if status.max_suction else words(status.suction)),
        ("Mop humidity", None if status.wetness is None
         else f"{words(status.mop_humidity)} ({status.wetness})"),
        ("Mop washing", _washing(status)),
        ("CleanGenius", "on" if status.cleangenius else None),
        ("Room settings", "on" if status.room_settings else None),
        ("Cleaned area", unit(status.cleaned_area, "m²")),
        ("Cleaning time", unit(status.cleaning_time, "min")),
        ("Mop station", words(status.station)),
        ("Detergent", words(status.detergent)),
    ]
    for name, part in status.consumables.items():
        values = [unit(part.percent, "%"), unit(part.hours, "h left")]
        rows.append((words(name).capitalize(), ", ".join(v for v in values if v)))
    lines += [f"  {label:14} {value}" for label, value in rows if value is not None]
    return "\n".join(lines)


#: command -> (method of DreameCloud, help)
COMMANDS = {
    "start": ("start", "start cleaning or continue after a pause"),
    "pause": ("pause", "pause the cleaning"),
    "stop": ("stop", "end the cleaning, the robot stays where it is"),
    "dock": ("return_to_dock", "end the cleaning and return to the station"),
    "locate": ("locate", "play a sound, the robot does not move"),
    "clean-station": ("start_station_cleaning", "start the cleaning of the washboard"),
    "continue-washing": ("continue_washing", "continue washing the mops after an interruption"),
    "empty-dust-box": ("start_station_task", "empty the dust box into the station (loud)"),
    "wash-mops": ("start_station_task", "wash the mops"),
    "dry-mops": ("start_station_task", "dry the mops"),
    "stop-drying": ("start_station_task", "stop drying the mops"),
    "clear-warning": ("clear_warning", "confirm the warning that the robot reports"),
}
#: setting -> (method of DreameCloud, allowed values, field of VacuumStatus, help)
SETTINGS = {
    "mode": ("set_cleaning_mode", CLEANING_MODES, "cleaning_mode", "what the next cleaning does"),
    "suction": ("set_suction", SUCTION_LEVELS, "suction", "suction level"),
    "humidity": ("set_mop_humidity", MOP_HUMIDITY_LEVELS, "mop_humidity", "how wet the mops are"),
}
#: command -> name from STATION_TASKS
TASKS = {"empty-dust-box": "empty", "wash-mops": "wash", "dry-mops": "dry",
         "stop-drying": "stop_drying"}
#: Commands with a value -> (form of the value, help)
WITH_VALUE = {
    "mop-washing": ("area:M2, time:MIN or room", "how often the mops are washed while cleaning"),
    "clean-rooms": ("ids of rooms from dreame-map, e.g. 1,3", "clean only these rooms"),
    "reset": (", ".join(RESET_ACTIONS), "set the counter of a wearing part back to 100 %"),
}
#: Waiting time (s) after a command before the state is read
SETTLE_SECONDS = 3
#: States of robot and station in which the station can be cleaned
_AT_STATION = {"charging", "charging_completed", "smart_charging", "idle", "drying"}
_STATION_FREE = {"idle", "drying"}


async def _status(cloud: DreameCloud, args: argparse.Namespace) -> int:
    """Read and print the status of all robots.

    Args:
        cloud: Client.
        args: Command line options.

    Returns:
        Exit code: 0 = all robots were read, 3 = at least one was not or none exists.
    """
    results = []
    failed = False
    for device in await cloud.list_vacuums():
        try:
            status = await cloud.get_status(device)
        except AuthError:
            raise
        except DreameError as ex:
            print(f"{device.name}: {ex}", file=sys.stderr)
            status = None
            failed = True
        results.append((device, status))
    if args.json:
        # the device id is personal data and not needed here
        print(json.dumps(
            [{"name": d.name, "model": d.model, "firmware": d.firmware, "online": d.online,
              "status": s.to_dict() if s else None} for d, s in results],
            indent=2, ensure_ascii=False))
    else:
        print("\n\n".join(_text(d, s) for d, s in results) or "The account has no robot vacuum.")
    return 3 if failed or not results else 0


async def _send(cloud: DreameCloud, device: Device, command: str) -> str | None:
    """Send a command that is not a setting.

    Args:
        cloud: Client.
        device: The robot.
        command: Key of COMMANDS.

    Returns:
        None, or why nothing was sent.

    Raises:
        DreameError: See DreameCloud.
    """
    method = getattr(cloud, COMMANDS[command][0])
    if command == "clean-station":
        status = await cloud.get_status(device, consumables=False)
        if (status.state not in _AT_STATION or status.station not in _STATION_FREE
                or status.charging not in ("charging", "charging_completed")):
            return (f"the robot has to be at its station, which must not be busy "
                    f"(state {status.state}, station {status.station}, {status.charging})")
    elif command in TASKS:
        possible = await cloud.get_station_tasks(device)
        if TASKS[command] not in possible:
            names = ", ".join(c for c, task in TASKS.items() if task in possible) or "nothing"
            return f"not possible now; the station can do: {names}"
        await method(device, TASKS[command])
        return None
    elif command == "continue-washing":
        status = await cloud.get_status(device, consumables=False)
        if status.station != "paused":
            return f"washing the mops is not interrupted (station {status.station})"
    elif command == "clear-warning":
        status = await cloud.get_status(device, consumables=False)
        if not status.clearable:
            return f"there is no warning to confirm (number {status.error_code})"
        await method(device, status.error_code)
        return None
    await method(device)
    return None


async def _reset(cloud: DreameCloud, device: Device, name: str) -> str | None:
    """Set a counter back after asking the user.

    Args:
        cloud: Client.
        device: The robot.
        name: Key of RESET_ACTIONS.

    Returns:
        None, or why nothing was sent.

    Raises:
        DreameError: See DreameCloud.
    """
    part = (await cloud.get_consumables(device)).get(name)
    if part is None:
        return f"the robot does not report {name}"
    if part.percent == 100:
        return f"{name} is at 100 % already"
    print(f"{name}: {part.percent} %, {part.hours} h left. Setting it back to 100 % cannot be "
          "undone. Continue? [y/N] ", end="", file=sys.stderr, flush=True)
    if input().strip().lower() not in ("y", "yes"):
        return "cancelled"
    await cloud.reset_consumable(device, name)
    return None


async def _clean_rooms(
    cloud: DreameCloud, device: Device, value: str, repeat: int
) -> str | None:
    """Clean single rooms after checking the map and the state.

    Args:
        cloud: Client.
        device: The robot.
        value: E.g. "1,3", checked by the parser.
        repeat: How often each room is cleaned.

    Returns:
        None, or why nothing was sent.

    Raises:
        DreameError: See DreameCloud.
    """
    chosen = [int(number) for number in value.split(",")]
    current = await cloud.get_map(device)
    names = {room.id: _room_name(room) for room in current.rooms}
    if not current.saved:
        return "the robot has no saved map or does not know where it is on it"
    unknown = [number for number in chosen if number not in names]
    if unknown or len(set(chosen)) != len(chosen):
        return "choose each room once: " + ", ".join(f"{n} {name}" for n, name in names.items())
    status = await cloud.get_status(device, consumables=False)
    if (status.state not in _AT_STATION or status.station not in (None, *_STATION_FREE)
            or (status.error and not status.warning)):
        return (f"the robot must not have a task or an error (state {status.state}, "
                f"station {status.station}, error {status.error})")
    await cloud.clean_rooms(device, chosen, repeat)
    print("Rooms: " + ", ".join(names[number] for number in chosen)
          + (f", {repeat} times" if repeat > 1 else ""))
    return None


async def _set_washing(cloud: DreameCloud, device: Device, value: str) -> str | None:
    """Set how often the mops are washed.

    Args:
        cloud: Client.
        device: The robot.
        value: E.g. "area:15" or "room", checked by the parser.

    Returns:
        None, or why nothing was sent.

    Raises:
        DreameError: See DreameCloud.
    """
    kind, _, interval = value.partition(":")
    try:
        await cloud.set_mop_washing(device, kind, int(interval) if interval else None)
    except ValueError as ex:
        return str(ex)
    return None


async def _control(cloud: DreameCloud, args: argparse.Namespace) -> int:
    """Send one command or setting to one robot and show the result afterwards.

    Args:
        cloud: Client.
        args: Command line options.

    Returns:
        Exit code: 0 = the robot accepted it, 1 = it accepted a setting but reports
        another value, a task was not seen to begin or nothing was sent, 3 = no unambiguous robot.
    """
    device = await _choose(cloud, args.vacuum)
    if device is None:
        return 3
    setting = SETTINGS.get(args.command)
    if setting:
        await getattr(cloud, setting[0])(device, args.value)
    else:
        if args.command == "reset":
            problem = await _reset(cloud, device, args.value)
        elif args.command == "clean-rooms":
            problem = await _clean_rooms(cloud, device, args.value, args.repeat)
        elif args.command == "mop-washing":
            problem = await _set_washing(cloud, device, args.value)
        else:
            problem = await _send(cloud, device, args.command)
        if problem:
            print(f"Nothing was sent: {problem}", file=sys.stderr)
            return 1
    print(f"{device.name}: {args.command} accepted")
    started = True
    try:
        if args.command in TASKS:
            started = await cloud.wait_for_station_task(device, TASKS[args.command])
            print("The robot confirms it." if started else
                  "The robot does not confirm it. Look at the station "
                  "before you repeat it.", file=sys.stdout if started else sys.stderr)
        else:
            await asyncio.sleep(SETTLE_SECONDS)
        status = await cloud.get_status(device)
    except DreameError as ex:
        print(f"The state could not be read: {ex}", file=sys.stderr)
    else:
        print(f"State: {(status.state or 'unknown').replace('_', ' ')}")
        if args.command in TASKS:
            # changes earlier than the state of the robot
            print(f"Mop station: {(status.station or 'unknown').replace('_', ' ')}")
        if status.error:
            print(f"{'Warning' if status.warning else 'Error'}: "
                  f"{status.error.replace('_', ' ')} ({status.error_code})")
        if args.command == "reset":
            part = status.consumables.get(args.value)
            print(f"{args.value}: {part.percent if part else '?'} %")
            if not part or part.percent != 100:
                print("The robot does not report 100 %.", file=sys.stderr)
                return 1
        if args.command == "mop-washing":
            print(f"Mop washing: {_washing(status)}")
            if _washing(status) != args.value:
                print("The robot does not report the new value.", file=sys.stderr)
                return 1
        if setting:
            print(f"Cleaning mode: {status.cleaning_mode}, suction: {status.suction}, "
                  f"mop humidity: {status.mop_humidity} ({status.wetness})")
            if status.cleangenius or status.room_settings:
                print("CleanGenius or room settings are on in the Dreamehome app, "
                      "they replace mode, suction and mop humidity.")
            if getattr(status, setting[2]) != args.value:
                print("The robot does not report the new value.", file=sys.stderr)
                return 1
    return 0 if started else 1


async def _map(cloud: DreameCloud, args: argparse.Namespace) -> int:
    """Read the map of one robot and save it as a drawing.

    Args:
        cloud: Client.
        args: Command line options.

    Returns:
        Exit code: 0 = saved, 1 = the file cannot be written, 3 = no unambiguous robot.
    """
    device = await _choose(cloud, args.vacuum)
    if device is None:
        return 3
    return _save_map(await cloud.get_map(device), args.file)


def _room_name(room: Room) -> str:
    """Name a room for the terminal.

    Args:
        room: Room of a map.
    """
    return room.name or f"{room.kind.replace('_', ' ')} {room.number}"


def _save_map(result: VacuumMap, file: str) -> int:
    """Save a map as a drawing and describe it.

    Args:
        result: The map.
        file: File to write.

    Returns:
        Exit code: 0 = saved, 1 = the file cannot be written.
    """
    path = pathlib.Path(file).expanduser()
    try:
        # a floor plan is personal: readable for the user only
        path.touch(mode=0o600)
        path.chmod(0o600)
        path.write_text(result.svg(), encoding="utf-8")
    except OSError as ex:
        print(f"Cannot write the map: {ex}", file=sys.stderr)
        return 1
    print(f"Map: {result.width} x {result.height} pixels of {result.grid_size} mm, "
          f"rotation {result.rotation}, {len(result.tracks)} tracks, "
          f"robot {'shown' if result.robot else 'unknown'}, "
          f"station {'shown' if result.station else 'unknown'}")
    for room in result.rooms:
        reason = result.missed.get(room.id)
        print(f"  {room.id:3} {_room_name(room):24} {room.area:5.1f} m²"
              + (f"  not reached: {reason.replace('_', ' ')}" if reason else ""))
    print(f"Saved as {path} - it shows the floor plan of your home, share it with care.")
    return 0


def _line(number: int, cleaning: Cleaning) -> str:
    """Format a cleaning for the terminal.

    Args:
        number: Position in the list, 1 = newest.
        cleaning: The cleaning.
    """
    details = [cleaning.kind, cleaning.result, cleaning.reason,
               None if cleaning.method == "default_mode" else cleaning.method,
               cleaning.suction, None if cleaning.mop is None else
               "with mops" if cleaning.mop else "without mops",
               None if cleaning.file else "no map",
               f"{len(cleaning.missed)} rooms not reached" if cleaning.missed else None]
    return (f"{number:3}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(cleaning.start))}  "
            f"{'?' if cleaning.area is None else cleaning.area:>4} m²  "
            f"{'?' if cleaning.minutes is None else cleaning.minutes:>4} min  "
            + ", ".join(d.replace("_", " ") for d in details if d))


async def _history(cloud: DreameCloud, args: argparse.Namespace) -> int:
    """Show the finished cleanings of one robot or save the map of one of them.

    Args:
        cloud: Client.
        args: Command line options.

    Returns:
        Exit code: 0 = ok, 1 = no such cleaning or the file cannot be written,
        3 = no unambiguous robot.
    """
    device = await _choose(cloud, args.vacuum)
    if device is None:
        return 3
    cleanings = await cloud.get_history(device)
    if args.map:
        number, file = args.map
        if not number.isdecimal() or not 1 <= int(number) <= len(cleanings):
            print(f"There is no cleaning {number}, choose 1 to {len(cleanings)}.", file=sys.stderr)
            return 1
        return _save_map(await cloud.get_cleaning_map(device, cleanings[int(number) - 1]), file)
    if args.json:
        # without the name of the map file, it is personal data
        print(json.dumps([{k: v for k, v in dataclasses.asdict(c).items() if k != "file"}
                          for c in cleanings], indent=2, ensure_ascii=False))
    else:
        print("\n".join(_line(n, c) for n, c in enumerate(cleanings, 1))
              or "The cloud has no cleanings of this robot.")
    return 0


async def _choose(cloud: DreameCloud, name: str | None) -> Device | None:
    """Find the robot that is meant.

    Args:
        cloud: Client.
        name: Option --vacuum or None.

    Returns:
        None if it is not unambiguous; the message was printed.
    """
    devices = await cloud.list_vacuums()
    found = [d for d in devices if name in (None, d.name)]
    if len(found) == 1:
        return found[0]
    names = ", ".join(d.name for d in devices) or "none"
    print(f"Choose one robot with --vacuum NAME. Available: {names}", file=sys.stderr)
    return None


def _parser(prog: str, description: str) -> argparse.ArgumentParser:
    """Create a parser with the options both commands have.

    Args:
        prog: Name of the command.
        description: Text for the help.

    Returns:
        The parser.
    """
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("--user", help="e-mail or phone number of the Dreamehome account")
    parser.add_argument("--region", help="server region (default: eu)")
    parser.add_argument("--save-login", action="store_true",
                        help="save the login tokens (not the password) for the next call")
    return parser


def _execute(
    args: argparse.Namespace,
    job: Callable[[DreameCloud, argparse.Namespace], Awaitable[int]],
) -> int:
    """Log in, run a job and translate errors into messages.

    Args:
        args: Command line options.
        job: What to do with the client; returns the exit code.

    Returns:
        Exit code: that of the job, 1 = failed, 2 = login refused, 4 = not confirmed.
    """
    saved = load_login()
    try:
        if saved and args.user in (None, saved[0]) and args.region in (None, saved[1]):
            username, region, session = saved
            password = None
        else:
            username, region, session = args.user, args.region or "eu", None
            if not username:
                # on stderr, so that the output of --json stays clean
                print("Dreamehome user (e-mail or phone): ", end="", file=sys.stderr, flush=True)
                username = input().strip()
            password = getpass.getpass("Password (not shown): ")

        def keep(new: Session) -> None:
            """Save a new session.

            Args:
                new: Session after a login or renewal.
            """
            save_login(username, region, new)

        async def run() -> int:
            """Run the job with a client."""
            # a saved login has to follow every renewal, otherwise it becomes invalid
            on_session = keep if args.save_login or session else None
            async with DreameCloud(username, password, region=region, session=session,
                                   on_session=on_session) as cloud:
                return await job(cloud, args)

        return asyncio.run(run())
    except AuthError as ex:
        print(f"Login failed: {ex}", file=sys.stderr)
        if saved:
            print("Run dreame-status --forget-login and log in again.", file=sys.stderr)
        return 2
    except NotConfirmedError as ex:
        print(f"Unclear: {ex}\nCheck the robot or dreame-status before you repeat it.",
              file=sys.stderr)
        return 4
    except DreameError as ex:
        print(f"Failed: {ex}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    """Run ``dreame-status``.

    Args:
        argv: Arguments without the program name, None = from the command line.

    Returns:
        Exit code, see :func:`_execute` and :func:`_status`.
    """
    parser = _parser("dreame-status", "Show the status of Dreame robot vacuums (read-only).")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--forget-login", action="store_true", help="delete the saved login and exit")
    args = parser.parse_args(argv)
    if args.forget_login:
        session_file().unlink(missing_ok=True)
        print("The saved login was deleted.")
        return 0
    return _execute(args, _status)


def map_main(argv: list[str] | None = None) -> int:
    """Run ``dreame-map``.

    Args:
        argv: Arguments without the program name, None = from the command line.

    Returns:
        Exit code, see :func:`_execute` and :func:`_map`.
    """
    parser = _parser("dreame-map", "Save the map of a Dreame robot vacuum as a drawing (SVG). "
                                   "The robot does not move.")
    parser.add_argument("file", help="file to write, e.g. ~/map.svg; opens in a web browser")
    parser.add_argument("--vacuum", metavar="NAME", help="name of the robot if there are several")
    return _execute(parser.parse_args(argv), _map)


def history_main(argv: list[str] | None = None) -> int:
    """Run ``dreame-history``.

    Args:
        argv: Arguments without the program name, None = from the command line.

    Returns:
        Exit code, see :func:`_execute` and :func:`_history`.
    """
    parser = _parser("dreame-history", "Show the last cleanings of a Dreame robot vacuum "
                                       "(read-only, the robot is not asked).")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--map", nargs=2, metavar=("NUMBER", "FILE"),
                       help="save the map of a cleaning from the list as a drawing (SVG)")
    group.add_argument("--json", action="store_true", help="print JSON with the raw values")
    parser.add_argument("--vacuum", metavar="NAME", help="name of the robot if there are several")
    return _execute(parser.parse_args(argv), _history)


def control_main(argv: list[str] | None = None) -> int:
    """Run ``dreame-control``.

    Args:
        argv: Arguments without the program name, None = from the command line.

    Returns:
        Exit code, see :func:`_execute` and :func:`_control`.
    """
    parser = _parser("dreame-control", "Send a command or a setting to a Dreame robot vacuum.")
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.epilog = "commands:\n" + "\n".join(
        f"  {name:16} {text}" for name, (_, text) in COMMANDS.items())
    parser.epilog += "\n\nsettings with their values:\n" + "\n".join(
        f"  {name:16} {text}: {', '.join(values)}"
        for name, (_, values, _, text) in SETTINGS.items())
    parser.epilog += "\n" + "\n".join(
        f"  {name:16} {text}: {values}" for name, (values, text) in WITH_VALUE.items())
    parser.add_argument("command", choices=[*COMMANDS, *SETTINGS, *WITH_VALUE])
    parser.add_argument("value", nargs="?", help="new value or rooms, not for simple commands")
    parser.add_argument("--repeat", type=int, choices=range(1, MAX_REPEAT + 1), default=1,
                        help="how often clean-rooms cleans each room")
    parser.add_argument("--vacuum", metavar="NAME", help="name of the robot if there are several")
    args = parser.parse_args(argv)
    if args.command in WITH_VALUE:
        fits = (args.value in RESET_ACTIONS if args.command == "reset"
                else re.fullmatch(r"[1-9]\d{0,2}(,[1-9]\d{0,2})*" if args.command == "clean-rooms"
                                  else r"room|(area|time):[1-9]\d{0,2}", args.value or ""))
        if not fits:
            parser.error(f"{args.command} needs {WITH_VALUE[args.command][0]}")
        return _execute(args, _control)
    values = SETTINGS[args.command][1] if args.command in SETTINGS else (None,)
    if args.value not in values:
        parser.error(f"{args.command} needs one of: {', '.join(values)}"
                     if args.command in SETTINGS else f"{args.command} takes no value")
    return _execute(args, _control)


if __name__ == "__main__":
    sys.exit(main())
