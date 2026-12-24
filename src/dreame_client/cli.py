"""Commands ``dreame-status``, ``dreame-map`` (read-only) and ``dreame-control``."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import pathlib
import sys
import tempfile
from typing import Any, Awaitable, Callable

from .client import DreameCloud
from .errors import AuthError, DreameError, NotConfirmedError
from .models import (
    CLEANING_MODES,
    MOP_HUMIDITY_LEVELS,
    SUCTION_LEVELS,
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
        ("CleanGenius", "on" if status.cleangenius else None),
        ("Room settings", "on" if status.room_settings else None),
        ("Cleaned area", unit(status.cleaned_area, "m²")),
        ("Cleaning time", unit(status.cleaning_time, "min")),
        ("Mop station", words(status.station)),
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
    "clear-warning": ("clear_warning", "confirm the warning that the robot reports"),
}
#: setting -> (method of DreameCloud, allowed values, field of VacuumStatus, help)
SETTINGS = {
    "mode": ("set_cleaning_mode", CLEANING_MODES, "cleaning_mode", "what the next cleaning does"),
    "suction": ("set_suction", SUCTION_LEVELS, "suction", "suction level"),
    "humidity": ("set_mop_humidity", MOP_HUMIDITY_LEVELS, "mop_humidity", "how wet the mops are"),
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


async def _control(cloud: DreameCloud, args: argparse.Namespace) -> int:
    """Send one command or setting to one robot and show the result afterwards.

    Args:
        cloud: Client.
        args: Command line options.

    Returns:
        Exit code: 0 = the robot accepted it, 1 = it accepted a setting but reports
        another value or nothing was sent, 3 = no unambiguous robot.
    """
    device = await _choose(cloud, args.vacuum)
    if device is None:
        return 3
    setting = SETTINGS.get(args.command)
    if setting:
        await getattr(cloud, setting[0])(device, args.value)
    else:
        problem = await _send(cloud, device, args.command)
        if problem:
            print(f"Nothing was sent: {problem}", file=sys.stderr)
            return 1
    print(f"{device.name}: {args.command} accepted")
    await asyncio.sleep(SETTLE_SECONDS)
    try:
        status = await cloud.get_status(device)
    except DreameError as ex:
        print(f"The state could not be read: {ex}", file=sys.stderr)
    else:
        print(f"State: {(status.state or 'unknown').replace('_', ' ')}")
        if status.error:
            print(f"{'Warning' if status.warning else 'Error'}: "
                  f"{status.error.replace('_', ' ')} ({status.error_code})")
        if setting:
            print(f"Cleaning mode: {status.cleaning_mode}, suction: {status.suction}, "
                  f"mop humidity: {status.mop_humidity} ({status.wetness})")
            if status.cleangenius or status.room_settings:
                print("CleanGenius or room settings are on in the Dreamehome app, "
                      "they replace mode, suction and mop humidity.")
            if getattr(status, setting[2]) != args.value:
                print("The robot does not report the new value.", file=sys.stderr)
                return 1
    return 0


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
    result = await cloud.get_map(device)
    path = pathlib.Path(args.file).expanduser()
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
        name = room.name or f"{room.kind.replace('_', ' ')} {room.number}"
        print(f"  {room.id:3} {name:24} {room.area:5.1f} m²")
    print(f"Saved as {path} - it shows the floor plan of your home, share it with care.")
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
        f"  {name:14} {text}" for name, (_, text) in COMMANDS.items())
    parser.epilog += "\n\nsettings with their values:\n" + "\n".join(
        f"  {name:14} {text}: {', '.join(values)}"
        for name, (_, values, _, text) in SETTINGS.items())
    parser.add_argument("command", choices=[*COMMANDS, *SETTINGS])
    parser.add_argument("value", nargs="?", help="new value, only for settings")
    parser.add_argument("--vacuum", metavar="NAME", help="name of the robot if there are several")
    args = parser.parse_args(argv)
    values = SETTINGS[args.command][1] if args.command in SETTINGS else (None,)
    if args.value not in values:
        parser.error(f"{args.command} needs one of: {', '.join(values)}"
                     if args.command in SETTINGS else f"{args.command} takes no value")
    return _execute(args, _control)


if __name__ == "__main__":
    sys.exit(main())
