# Changelog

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
