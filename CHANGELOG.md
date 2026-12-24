# Changelog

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
