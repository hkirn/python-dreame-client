# python-dreame-client

*[Deutsche Fassung](README.de.md)*

Unofficial Python library and command line tools for Dreame robot vacuums that
are registered in the **Dreamehome** app: read the status and send basic commands.

**Based on [dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) by Tasshack**, the
integration for Home Assistant. The knowledge about the protocol, the ids, value names, model data
and the format of the maps come from there. This library is a smaller, independent client for use
without Home Assistant. It is not made or supported by Tasshack, so please report problems with it
[here](#reporting-problems).

**Made mainly for [Cleanfish](https://github.com/hkirn/cleanfish)**, an unofficial app for phones
with Sailfish OS. It shows the status and the map of the robot, starts and stops cleanings and
sets mode, suction and mop humidity. What the app needs decides which functions are added here,
but the library does not depend on it and works in any Python program.

- Login, device list, status, wearing parts
- Start, pause, stop, return to the station, locate
- Set the cleaning mode and the suction level
- Read the map with rooms and save it as a drawing
- Choose how often the mops are washed, let the station empty, wash and dry
- Read the last cleanings with their maps
- Asynchronous, only one direct dependency (`httpx`), no Home Assistant
- The password does not have to be stored: the login is renewed with tokens

> **Not affiliated with Dreame.** The interface is not documented by the
> manufacturer. Dreame can change or block it at any time. Use at your own risk.

## Supported devices

| Device | Status |
|---|---|
| L10s Ultra Gen 2 (`dreame.vacuum.r2469x`, firmware 4.3.9_1642, region `eu`) | tested |
| other vacuums in the Dreamehome app | not tested; 771 model codes are known from the original project, 633 of them with a cleaning mode that can be set. For the others the mode is only shown as a raw value |
| devices in the Xiaomi Home, MOVA or Trouver app | not supported |

The robot is always reached through the Dreame cloud; there is no local access.
The Dreamehome app stayed logged in when it was used next to this library.

**Set up the robot in the Dreamehome app first:** connect it to the Wi-Fi and add it to your
account there. This library cannot do that, it only finds robots that are already in the account.

## Installation

Python 3.11 or newer (run with 3.14 so far; for 3.11 only the syntax was checked).

```bash
git clone https://github.com/hkirn/python-dreame-client.git
cd python-dreame-client
python3 -m venv .venv
.venv/bin/pip install -e .
```

The git submodule (about 140 MB) is only needed for development.

## Command line

The first call asks for the user name and password of the Dreamehome app. An
account that was created with Google or Apple may need a password first (set it
in the app).

### dreame-status

Read-only.

```console
$ .venv/bin/dreame-status
Robbi (dreame.vacuum.r2469x, firmware 4.3.9_1642)
  State          sweeping and mopping
  Error          none
  Battery        98 %
  Charging       not charging
  Cleaning mode  sweeping and mopping
  Suction        standard
  Cleaned area   5 m²
  Cleaning time  5 min
  Mop station    idle
  Main brush     83 %, 250 h left
  Side brush     75 %, 150 h left
  Filter         66 %, 100 h left
  Sensors        35 %, 10 h left
```

| Option | Meaning |
|---|---|
| `--user NAME` | e-mail or phone number of the account |
| `--region CODE` | server region, default `eu`; no other region was tested |
| `--save-login` | save the login for the next calls, see [Security](#security) |
| `--json` | print JSON on stdout, without the device id |
| `--forget-login` | delete the saved login |

### dreame-control

Sends **one** command and shows the state three seconds later.

```bash
.venv/bin/dreame-control locate
```

| Command | Meaning |
|---|---|
| `start` | start cleaning **everything** with the current settings, or continue after a pause; the robot moves |
| `clean-rooms IDS` | clean only these rooms with the current settings, e.g. `clean-rooms 1,3`; `dreame-map` shows the ids, `--repeat 2` cleans each room twice (up to 3); the robot moves |
| `pause` | pause the cleaning |
| `stop` | end the cleaning, the robot stays where it is |
| `dock` | end the cleaning, the robot returns to its station |
| `locate` | play a sound, the robot does not move |
| `clean-station` | start the program for cleaning the washboard; only at the station, **the robot may drive out** |
| `continue-washing` | continue washing the mops after an interruption, e.g. an empty water tank |
| `empty-dust-box` | empty the dust box into the station; **loud** |
| `wash-mops`, `dry-mops`, `stop-drying` | wash the mops, start or stop drying them |
| `reset PART` | set the counter of `main_brush`, `side_brush`, `filter`, `sensors` or `mop_pad` back to 100 % after replacing or cleaning the part; asks first, **cannot be undone** |
| `clear-warning` | confirm the reported warning, e.g. the reminder to clean the washboard |

The commands for the station are only sent while the robot rests in it without a task. Then
`dreame-control` asks for up to 20 seconds whether the station has begun. If the robot does not
report that, the exit code is 1; look at the station before you repeat the command.

Settings can be changed the same way. The robot does not move:

```bash
.venv/bin/dreame-control mode sweeping
```

| Setting | Values |
|---|---|
| `mode` | `sweeping`, `mopping`, `sweeping_and_mopping`, `mopping_after_sweeping` |
| `suction` | `quiet`, `standard`, `strong`, `turbo`; also switches off the maximum suction |
| `humidity` | `slightly_dry`, `moist`, `wet`; `wet` is refused if the mops are washed too seldom |
| `mop-washing` | how often the mops are washed during a cleaning: `area:15` (every 15 m², 10 to 35), `time:20` (every 20 min, 10 to 50) or `room` (after every room). At most 20 with the humidity `wet` |

They count for the next cleaning. Do not change `mode` or `mop-washing` during a cleaning. While
**CleanGenius** or **settings per room** are on in the Dreamehome app, the robot
ignores mode, suction and humidity; `dreame-control` and `dreame-status` show that. Exit code 1 also means
that the robot accepted a setting but still reports the old value.

`--user`, `--region` and `--save-login` work as above. `--vacuum NAME` selects
the robot if the account has several.

A command is never repeated automatically. If the answer is missing, the result
is reported as unclear (exit code 4): check the robot before you try again.

Do not send `pause` or `stop` while the station washes, dries or drains or while
the robot maps the home. These cases need other commands that are not implemented.

### dreame-map

```bash
.venv/bin/dreame-map ~/map.svg
```

Saves the map as a drawing (SVG) that opens in a web browser: rooms, walls, station (green),
robot (red) and the way of the last cleaning (white). The robot only uploads the map, it does
not move. The options `--user`, `--region`, `--save-login` and `--vacuum` work as above.

The file shows the floor plan of your home and is readable for your own user only. An existing
file is overwritten. Do not add it to public bug reports.

### dreame-history

```bash
.venv/bin/dreame-history
.venv/bin/dreame-history --map 1 ~/cleaning.svg
```

Lists up to 30 finished cleanings, the newest first: start, area, duration, kind and result.
`--map NUMBER FILE` saves the map of one of them, as `dreame-map` does. `--json` prints all
recorded values without the name of the map file. The data come from the cloud, the robot is not
asked. The other options work as above.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | failed, e.g. no connection or command refused |
| 2 | login refused (also wrong command line options) |
| 3 | no robot, robot not reachable or `--vacuum` missing |
| 4 | command sent but not confirmed |

## Library

```python
import asyncio
from dreame_client import DreameCloud, DreameError

async def main():
    async with DreameCloud("user@example.org", "password", region="eu") as cloud:
        for vacuum in await cloud.list_vacuums():
            try:
                status = await cloud.get_status(vacuum)
            except DreameError as error:
                print(vacuum.name, "failed:", error)
                continue
            print(vacuum.name, status.state, status.battery)

asyncio.run(main())
```

### DreameCloud

| Method | Meaning |
|---|---|
| `login()` | check the credentials early; the other methods log in by themselves |
| `list_vacuums()` | list of `Device` (`id`, `name`, `model`, `firmware`, `online`) |
| `get_status(device)` | `VacuumStatus`, see below; with `consumables=False` in half the time |
| `get_consumables(device)` | only the consumables, they change slowly |
| `get_map(device)` | `VacuumMap`, see below; usually takes three requests |
| `get_history(device, limit=30)` | list of `Cleaning`, the newest first |
| `get_cleaning_map(device, cleaning)` | `VacuumMap` of one of them, if `cleaning.file` is set |
| `get_station_tasks(device)` | what the station can do now: names from `STATION_TASKS` (`empty`, `wash`, `dry`, `stop_drying`) |
| `get_properties(device, keys)` | raw values for `(siid, piid)` pairs |
| `start`, `pause`, `stop`, `return_to_dock`, `locate` `(device)` | commands |
| `clean_rooms(device, rooms, repeat=1)` | clean single rooms, given by `Room.id`; only if the map has `saved` and the robot has no task |
| `start_station_cleaning(device)` | see `can_clean_station(device)`; the robot has to be at its station |
| `continue_washing(device)` | continue if `status.station` is `paused`; `start` does not fit then |
| `start_station_task(device, task)` | only for a task that `get_station_tasks` has just returned |
| `wait_for_station_task(device, task, timeout=20)` | afterwards: `True` as soon as the robot reports that the task has begun; only reads |
| `reset_consumable(device, name)` | set a counter back to 100 %; `name` as in `status.consumables` |
| `set_mop_washing(device, kind, interval)` | setting; `kind` from `MOP_WASH_KINDS` (`area`, `time`, `room`), see `can_set_mop_washing(device.model)` and `mop_wash_limits(device.model, kind, status.wetness)` |
| `clear_warning(device, error_code)` | confirm a warning if `status.clearable` |
| `set_mop_humidity(device, level)` | setting; names in `mop_humidity_levels(device.model)` |
| `set_cleaning_mode(device, mode)`, `set_suction(device, level)` | settings; names in `cleaning_modes(device.model)` and `SUCTION_LEVELS` |
| `close()` | close the connections; not needed with `async with` |

### VacuumStatus

A value the robot did not report is `None`. Unknown numbers appear as
`unknown_<number>`.

| Field | Content |
|---|---|
| `state` | e.g. `sweeping`, `paused`, `returning`, `washing`, `charging_completed` |
| `error_code`, `error` | number (0 = none) and name of the error or warning |
| `warning`, `clearable` | it is only a warning; it can be confirmed with `clear_warning` |
| `battery` | % |
| `charging` | `charging`, `not_charging`, `charging_completed`, `return_to_charge` |
| `cleaning_mode` | `sweeping`, `mopping`, `sweeping_and_mopping`, `mopping_after_sweeping` |
| `suction` | `quiet`, `standard`, `strong`, `turbo` |
| `max_suction` | the robot uses its maximum instead of `suction` |
| `mop_humidity`, `wetness` | `slightly_dry`, `moist`, `wet` and the exact value (1 to 32) |
| `mop_wash_kind`, `mop_wash_interval` | `area` (m²), `time` (min), `room` or `intelligent`; the interval only for the first two |
| `cleangenius`, `room_settings` | on = the robot ignores `cleaning_mode` and `suction` |
| `cleaned_area`, `cleaning_time` | m² and min of the current cleaning; reset to 0 some time after the end |
| `station` | what the station does with the mops, e.g. `idle`, `washing`, `drying` |
| `task` | `none`, `complete` (everything), `rooms`, `zones`, `spots` or `other`; stays during a pause and while the mops are washed in between |
| `detergent` | `installed`, `low_detergent` (refill it soon) or `disabled` |
| `consumables` | name → `Consumable(percent, hours)` |
| `raw` | `"siid.piid"` → value as sent by the robot |

All names are listed in [codes.py](src/dreame_client/codes.py).

### Cleaning

| Field | Content |
|---|---|
| `start`, `minutes`, `area` | Unix time in s, duration, m² |
| `kind` | e.g. `cleaning` (everything), `segment_cleaning` (rooms), `zone_cleaning` |
| `result`, `reason` | `completed`, `interrupted`, `manually_ended`, `failed`; why it was interrupted |
| `method`, `suction`, `mop` | e.g. `cleangenius`; suction level; whether mops were attached |
| `missed` | rooms the robot did not reach: id -> reason, e.g. `blocked_by_door` |
| `file` | map file in the cloud (personal data) or `None` |
| `raw` | `"siid.piid"` → recorded value |

### VacuumMap

All positions are in mm in the coordinates of the robot; y grows upwards.

| Field | Content |
|---|---|
| `rooms` | list of `Room`: `id`, `name` ("" = none), `kind` (e.g. `kitchen`), `number`, `x`, `y` for a label, `area` in m² |
| `robot`, `station` | `Position` with `x`, `y`, `angle` or `None` |
| `tracks` | way of the robot: list of `Track` with `kind` and `points` |
| `saved` | the robot has saved the map and knows where it is; only then single rooms can be cleaned |
| `active` | ids of the rooms that are cleaned now if `status.task` is `rooms`; otherwise those of an earlier cleaning |
| `missed` | rooms the robot did not reach in this cleaning: id -> reason, e.g. `blocked_by_door` |
| `pixels`, `width`, `height` | one byte per pixel: `OUTSIDE`, `FLOOR`, `WALL` or the id of a room |
| `grid_size`, `left`, `top`, `rotation` | size of a pixel, position of the first one, rotation chosen in the app |
| `size`, `place(x, y)`, `rows()` | size of the drawing, position in it, rows of pixels; with rotation |
| `png(palette)`, `svg()` | drawing with own colors or complete |

### Keeping the login

`on_session` is called after every login and renewal. Save the new session each
time, a renewal may invalidate the old one.

```python
import asyncio, json
from pathlib import Path
from dreame_client import DreameCloud, Session

FILE = Path("session.json")

def save(session):
    FILE.touch(mode=0o600)
    FILE.write_text(json.dumps(session.to_dict()))

async def main():
    session = Session(**json.loads(FILE.read_text())) if FILE.exists() else None
    password = None if session else "password"
    async with DreameCloud("user@example.org", password, session=session, on_session=save) as cloud:
        print([vacuum.name for vacuum in await cloud.list_vacuums()])

asyncio.run(main())
```

### Watching the requests

`on_request` is called after every attempt with a `RequestInfo` (`name`, `seconds`,
`result`, `attempt`), e.g. `set_properties 4.4=1`, `0.41`, `HTTP 200, code 0, robot code 0`,
`1`. It contains no personal data. Requests that only read are given up after
`read_timeout` (8 s) and repeated up to twice; logins and commands have `timeout` (15 s).

### Errors

Every error is a subclass of `DreameError`.

| Class | Meaning |
|---|---|
| `AuthError` | password or session refused; a refused password is not sent again |
| `NoConnectionError` | server not reachable |
| `NoAnswerError` | server reached, but no answer in time; is also a `NoConnectionError` |
| `ServerError`, `RateLimitedError` | unusable answer, too many requests |
| `RequestError` | the cloud reported an error (`code`) |
| `DeviceUnavailableError` | the robot did not answer, e.g. it is offline |
| `CommandError` | the robot refused the command (`code`) |
| `NotSupportedError` | the setting cannot be changed on this model, nothing was sent |
| `NotConfirmedError` | command sent, but it is unknown whether the robot carries it out |

## Security

- The password is asked for, never stored and never printed. It is sent as a
  salted MD5 hash over TLS, as the server requires.
- `--save-login` stores the tokens in `~/.config/dreame-client/session.json`,
  readable only for your user (mode 0600) but **not encrypted**. Whoever has the
  file can control the robot. `--forget-login` deletes the file; it does not end
  the session on the server.
- A map is the floor plan of your home. The library neither saves nor logs it.
- `Device.id`, `Device.owner`, `Cleaning.file`, the tokens and `raw` do not belong in public bug reports.

## Known limits

- The modes `sweeping` and `sweeping_and_mopping` and the suction levels `quiet` and
  `standard` were set on the real robot and compared with the app. The other values
  follow the original code.
- Data of other models come from the original project and were never checked with a real
  robot. Where a feature depends on the firmware or on other values of the robot, the
  library leaves it out. Without a mop attached, the shown mode may be wrong.
- `humidity slightly_dry` and `clean-station` were tried with the real robot. For the station
  cleaning it leaves the station, also while it dries the mops. It reports `station_cleaning`
  within seconds and later `idle` and `not_charging`; then `return_to_dock` sends it back.
  `continue-washing` was tried after an empty water tank: the cleaning went on.
  `clear-warning` follows the original code and was not tried yet.
- `mop-washing` (all three kinds), the commands for the station, the history and the map of the
  newest cleaning were tried with the real robot and compared with the app. The robot may
  report the old state for some seconds after a command, and `state` stays `drying` while the dust
  box is emptied.
  The history of this robot contains no suction level. `reset` follows the original code and was
  not tried yet; the map of an eight weeks old
  cleaning was still available.
- The tested robot reports no value for the mop pads.
- It is not known how long a saved login stays valid without being used.
- The map of the real robot was compared with the app, also during a cleaning: shape, rooms,
  positions and way fit. Rotated maps and other formats were only compared with the original
  code. Sometimes the robot answers without a map; the request is then repeated twice. Carpets, no-go zones, furniture and obstacles are not decoded.
- Not implemented: cleaning single rooms, other settings, live updates.

## Reporting problems

Please open an [issue](https://github.com/hkirn/python-dreame-client/issues) with the version of
the library, the model and firmware of the robot (first line of `dreame-status`, without its
name), the region, the command and the error message. Reports about other models that work are
useful too.

**Do not publish** passwords, tokens, `Device.id`, `raw` or a map: it is the floor plan of your
home.

## Development

```bash
git submodule update --init
.venv/bin/pip install -e ".[test]"
.venv/bin/python -m unittest discover -s tests
```

The tests need neither network nor account. Those that compare with the
original are skipped without the submodule.

| Path | Content |
|---|---|
| `src/dreame_client/client.py` | `DreameCloud`: session, requests, commands |
| `src/dreame_client/protocol.py` | request format: headers, signature |
| `src/dreame_client/models.py` | data classes, conversion of the raw values |
| `src/dreame_client/codes.py` | names and ids, **generated** |
| `src/dreame_client/map.py` | decoding and drawing of the map |
| `src/dreame_client/cli.py` | `dreame-status`, `dreame-control`, `dreame-map`, `dreame-history` |
| `tools/sync_upstream.py` | takes over changes of the original |
| `third_party/dreame-vacuum` | original project (submodule), never modified |

### Taking over changes of the original

```bash
git -C third_party/dreame-vacuum fetch --tags
git -C third_party/dreame-vacuum checkout <new tag>
python3 tools/sync_upstream.py
.venv/bin/python -m unittest discover -s tests
```

- Value names, ids and model data are generated from the original.
- Login, headers and signature are written by hand. The tests compare their
  result with that of the original code.
- `sync_upstream.py` lists re-implemented functions that changed. Compare them by
  hand, then run it with `--reviewed`.

Changes made by Dreame itself only show up in a real request.

## How it was made

The code was mostly written by Claude, an AI model by Anthropic, on the basis of the original
project. The developer tested it with a real robot.

## License and credits

[MIT](LICENSE). Protocol, ids and value names come from
[dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) by Tasshack
([MIT](licenses/dreame-vacuum.LICENSE)). Thanks for the work behind it!

"Dreame" and "Dreamehome" are names of their respective owners and are only used
to describe what this library works with.
