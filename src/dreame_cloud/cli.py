"""Command ``dreame-status``: show the status of the robots of an account."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import pathlib
import sys
import tempfile
from typing import Any

from .client import DreameCloud
from .errors import AuthError, DreameError
from .models import Device, Session, VacuumStatus


def session_file() -> pathlib.Path:
    """Return the path of the saved login."""
    base = os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config"
    return pathlib.Path(base) / "dreame-cloud" / "session.json"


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
        ("Error", None if status.error_code is None else error),
        ("Battery", unit(status.battery, "%")),
        ("Charging", words(status.charging)),
        ("Cleaning mode", mode),
        ("Suction", words(status.suction)),
        ("Cleaned area", unit(status.cleaned_area, "m²")),
        ("Cleaning time", unit(status.cleaning_time, "min")),
        ("Station", words(status.station)),
    ]
    for name, part in status.consumables.items():
        values = [unit(part.percent, "%"), unit(part.hours, "h left")]
        rows.append((words(name).capitalize(), ", ".join(v for v in values if v)))
    lines += [f"  {label:14} {value}" for label, value in rows if value is not None]
    return "\n".join(lines)


async def _run(args: argparse.Namespace, username: str, password: str | None,
               region: str, session: Session | None) -> int:
    """Read and print the status of all robots.

    Args:
        args: Command line options.
        username: Account name.
        password: Password or None with a saved session.
        region: Server region.
        session: Saved session or None.

    Returns:
        Exit code: 0 = all robots were read, 3 = at least one was not or none exists.
    """
    def keep(new: Session) -> None:
        """Save a new session.

        Args:
            new: Session after a login or renewal.
        """
        save_login(username, region, new)

    # a saved login has to follow every renewal, otherwise it becomes invalid
    on_session = keep if args.save_login or session else None
    results = []
    failed = False
    async with DreameCloud(username, password, region=region, session=session,
                           on_session=on_session) as cloud:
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


def main(argv: list[str] | None = None) -> int:
    """Run the command.

    Args:
        argv: Arguments without the program name, None = from the command line.

    Returns:
        Exit code: 0 = ok, 1 = failed, 2 = login refused, 3 = robot not read.
    """
    parser = argparse.ArgumentParser(
        prog="dreame-status",
        description="Show the status of Dreame robot vacuums (read-only).")
    parser.add_argument("--user", help="e-mail or phone number of the Dreamehome account")
    parser.add_argument("--region", help="server region (default: eu)")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--save-login", action="store_true",
                        help="save the login tokens (not the password) for the next call")
    parser.add_argument("--forget-login", action="store_true", help="delete the saved login and exit")
    args = parser.parse_args(argv)

    if args.forget_login:
        session_file().unlink(missing_ok=True)
        print("The saved login was deleted.")
        return 0

    try:
        saved = load_login()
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
        return asyncio.run(_run(args, username, password, region, session))
    except AuthError as ex:
        print(f"Login failed: {ex}", file=sys.stderr)
        if saved:
            print("Run dreame-status --forget-login and log in again.", file=sys.stderr)
        return 2
    except DreameError as ex:
        print(f"Failed: {ex}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
