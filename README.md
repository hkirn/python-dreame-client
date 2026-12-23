# dreame-cloud

Unofficial asynchronous Python client for Dreame robot vacuums that are
registered in the **Dreamehome** app (not affiliated with Dreame): login, token renewal, device list, status
and the commands start, pause, stop, return to the station and locate.

Tested with a real L10s Ultra Gen 2 (`dreame.vacuum.r2469x`, region `eu`):
see "State" below. Dreame can change or block the interface at any time.

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

## dreame-status

```bash
.venv/bin/dreame-status
```

| Option | Meaning |
|---|---|
| `--user`, `--region` | account and server region (default `eu`) |
| `--json` | JSON on stdout |
| `--save-login` | saves the tokens, not the password, in `~/.config/dreame-cloud/session.json` (mode 0600, not encrypted) |
| `--forget-login` | deletes them |

Exit codes: 0 ok, 1 failed, 2 login refused, 3 robot not read.

## dreame-control

```bash
.venv/bin/dreame-control locate
```

| Command | Meaning |
|---|---|
| `start` | starts cleaning **everything** or continues after a pause; the robot moves |
| `pause` | pauses the cleaning |
| `stop` | ends the cleaning, the robot stays where it is |
| `dock` | ends the cleaning, the robot returns to its station |
| `locate` | plays a sound, the robot does not move |

`--user`, `--region` and `--save-login` work as above, `--vacuum NAME` selects
one of several robots. Additional exit code: 4 = the command was sent but not
confirmed. It is never repeated automatically; check the robot first.

Not handled specially, unlike in the original: washing, drying and draining in
the station and mapping. Do not send `pause` or `stop` during these.

## Library

```python
import asyncio
from dreame_cloud import DreameCloud

async def main():
    async with DreameCloud("user@example.org", "password", region="eu") as cloud:
        for vacuum in await cloud.list_vacuums():
            status = await cloud.get_status(vacuum)
            print(vacuum.name, status.state, status.battery)

asyncio.run(main())
```

Commands: `start`, `pause`, `stop`, `return_to_dock` and `locate`, each with the
vacuum as argument. After `NotConfirmedError` it is unknown whether the robot got
the command.

Every error is a subclass of `DreameError`. `status.raw` contains the values as
sent by the robot. The cleaning mode is only decoded for the L10s Ultra Gen 2;
other models show the raw value.

## State

- Login, device list, status and consumables were read from the real robot with
  `dreame-status`. It did not report a value for the mop pads.
- Cleaned area and time are reset to 0 some time after a cleaning, so they do
  not describe the last cleaning reliably.
- Token renewal without password works with the real server. How long a refresh
  token stays valid is not known.
- The cleaning mode "sweeping and mopping" was compared with the app. The other
  modes follow the original code.

- `locate`, `start` (also after a pause), `pause` and `dock` were tested with the
  real robot, including the states while cleaning, returning, emptying, washing
  and drying. `stop` is only tested against a simulated server.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```

## Taking over changes of the original

The original project is the git submodule `third_party/dreame-vacuum`, pinned to
a release and never modified. It is only needed for development.

```bash
git submodule update --init                              # after cloning
git -C third_party/dreame-vacuum fetch --tags
git -C third_party/dreame-vacuum checkout <new tag>
python3 tools/sync_upstream.py                           # generates codes.py
.venv/bin/python -m unittest discover -s tests
```

- Value names, property ids and model data are generated.
- Login, headers and signature are written by hand. The tests compare them with
  the result of the original code.
- `sync_upstream.py` lists re-implemented functions that changed in the original.
  Compare them by hand, then run it with `--reviewed`.

Changes made by Dreame itself only show up in a real request.

## Credits

Protocol and value names come from
[dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) by Tasshack (MIT,
see `licenses/`).
