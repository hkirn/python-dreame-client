# Changelog

## 0.14.0 – 2027-01-02

- `Cleaning.missed` and `VacuumMap.missed` name the rooms the robot did not reach and why, e.g.
  `blocked_by_door`; `dreame-history` and `dreame-map` show them

## 0.13.0 – 2027-01-02

- `VacuumStatus.task` tells whether the robot cleans everything, rooms, zones or spots
- `VacuumMap.active` names the rooms that are cleaned now

## 0.12.0 – 2027-01-02

- `clean_rooms(device, rooms, repeat=1)` cleans single rooms; `dreame-control clean-rooms 1,3`
- `VacuumMap.saved` tells whether the rooms of the map can be cleaned one by one

## 0.11.0 – 2027-01-01

- `NoAnswerError`, a kind of `NoConnectionError`: the server was reached but did not answer in time

## 0.10.1 – 2026-12-31

- Fix: a warning without meaning for the robot, e.g. "remove mop", hid an error reported behind it
- Fix: the reminder "remove mop" is shown for stations that do not wash the mops

## 0.10.0 – 2026-12-31

- `VacuumStatus.detergent` tells when the station runs out of detergent; the robot reports no error
  for this

## 0.9.0 – 2026-12-29

- Mop washing: `VacuumStatus.mop_wash_kind` and `mop_wash_interval`,
  `set_mop_washing(device, kind, interval)`, `mop_wash_limits()`
- Station: `get_station_tasks(device)` and `start_station_task(device, task)` for emptying the
  dust box and washing or drying the mops; `wait_for_station_task(device, task)` tells whether
  the robot reports that it has begun
- `reset_consumable(device, name)` sets the counter of a wearing part back
- History: `get_history(device)` and `get_cleaning_map(device, cleaning)`; new field `Device.owner`
- `dreame-history`; `dreame-control`: `mop-washing`, `reset`, `empty-dust-box`, `wash-mops`,
  `dry-mops`, `stop-drying`

## 0.8.0 – 2026-12-24

- `get_map(device)` reads the map: rooms with names and sizes, walls, robot, station and the
  way of the last cleaning; `VacuumMap.svg()` and `png()` draw it
- `dreame-map FILE` saves the map as a drawing
- Decryption of the maps in plain Python, no new dependency

## 0.7.1 – 2026-12-24

- `continue_washing(device)` and `dreame-control continue-washing`: go on after the station was
  interrupted, e.g. by an empty water tank

## 0.7.0 – 2026-12-24

- Mop humidity: `VacuumStatus.mop_humidity` and `wetness`, `set_mop_humidity(device, level)`
- `VacuumStatus.warning` tells warnings from errors; `clear_warning(device, error_code)`
- `start_station_cleaning(device)` for cleaning the washboard
- `dreame-control`: `humidity`, `clear-warning`, `clean-station`

## 0.6.1 – 2026-12-24

- No dependency on `pycryptodome` any more: the one header that needs AES is encrypted with a
  small function in plain Python

## 0.6.0 – 2026-12-24

- `get_status(device, consumables=False)` needs one request to the robot instead of two
- `get_consumables(device)`

## 0.5.1 – 2026-12-24

- Code 80001 of the cloud ("device offline", often wrong): reading is repeated up to twice,
  then `DeviceUnavailableError`; changes are never repeated and raise `NotConfirmedError`

## 0.5.0 – 2026-12-24

- `on_request` reports duration and result of every request, e.g. for a log
- Requests that only read are given up after 8 s instead of 15 s (`read_timeout`)

## 0.4.0 – 2026-12-24

- Cleaning modes, renumbered and meaningless warnings for all models of the original
  project; not tested with other models than the L10s Ultra Gen 2
- `cleaning_modes(model)`

## 0.3.0 – 2026-12-24

- `set_cleaning_mode()` and `set_suction()`, `dreame-control mode` and `suction`
- `VacuumStatus`: `max_suction`, `cleangenius`, `room_settings`
- `NotSupportedError`

## 0.2.0 – 2026-12-23

- Repository and package are now called `python-dreame-client` / `dreame_client`
- Commands `start`, `pause`, `stop`, `return_to_dock` and `locate`
- `dreame-control`
- `CommandError` and `NotConfirmedError`; commands are never repeated automatically
- `dreame-status`: the line "Station" is now called "Mop station"

## 0.1.0 – 2026-12-23

- Login, token renewal, device list and status
- `dreame-status` with JSON output and optional saved login
- `tools/sync_upstream.py` to take over changes of dreame-vacuum
