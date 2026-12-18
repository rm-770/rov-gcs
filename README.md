# AAST Triton ROVs – Ground Control Station

Topside ground control station (Python and Qt) plus bottomside services for an ROV:
gamepad and keyboard control, MAVLink vehicle link, MNFLTY payloads (two grippers, two pumps),
four-camera video, and an admin channel. Everything communicates through an event bus.

## How it works
The GCS is a set of threads (input, MAVLink, payloads, video, admin, GUI) that never call each
other. They publish and subscribe to events on a shared event bus, each with its own queue.
Only the GUI thread touches widgets.

```
Gamepad/keys -> Input sampler -> [ Event bus ] <-> Vehicle link ---UDP 14550--- MAVProxy -> autopilot
                 Profiles ------>      |      <-> Payload client --TCP 9100--- bridge -> Arduino
                                       |      <-> Admin client ----TCP 8765--- admin server
                                  Qt GUI      <-- Video viewer <--UDP 5600--- camera streamer
```
Full design notes and reasoning are in the Sphinx documentation (`docs/`, build instructions below).


## Requirements
- Python 3.12 (pygame has no pre-built packages for 3.14 yet)
- Windows, Linux or macOS. The commands below are for Windows PowerShell.

## Setup
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,docs]"
```

## Run the GCS (topside)
```powershell
python -m gcs                      # GUI, uses config/default.yaml
python -m gcs --headless           # no GUI (logs only)
python -m gcs --config my.yaml     # use another config file
```
Close the window or press Ctrl+C to stop.

## Run the bottomside (on the vehicle computer, or locally for testing)
Each command runs in its own terminal.
```powershell
python -m bottomside.admin_server                  # admin commands (reboot, restart service, ...)
python -m bottomside.mnflty_bridge --simulate      # payload bridge; drop --simulate for real hardware
python -m bottomside.camera_streamer               # up to four cameras (test patterns by default)
python scripts\fake_vehicle.py                     # pretend ArduSub, for testing without a vehicle
```
Arduino firmware: `firmware/mnflty_payloads/mnflty_payloads.ino`.

On the real vehicle, run MAVProxy with `--out=udp:<laptop address>:14550`.

## Configuration
- `config/default.yaml`: topside settings (addresses, ports, rates, timeouts, GUI).
- `config/bottomside.yaml`: bottomside settings (admin token and service whitelist, MNFLTY
  serial port, cameras, video destination).
- `config/profiles/*.json`: input mapping profiles.

Before real use: change the admin `token` (in both files), set `dry_run: false` on the vehicle
only, set the correct `serial_port`, and replace the placeholder service names.

## Develop
```powershell
python -m pytest
python -m ruff check .
python -m sphinx -b html docs docs\_build\html
```

## Layout
- `src/gcs/`: topside code
  - `core`: event bus, event types, config, logging, shutdown
  - `input`: devices, sampler, dead-zones, mappings, profiles, learn mode, binding editor
  - `vehicle`: MAVLink link, failsafe, command tracking, motion maths
  - `payloads`: MNFLTY client, button controls, payload state
  - `video`: viewer and overlay
  - `admin`: admin client, service thread, health monitor
  - `gui`: window, panels, bindings tab, status logic
- `src/bottomside/`: admin server, MNFLTY bridge, simulated microcontroller, camera streamer
- `src/tether/`: wire formats shared by both sides (MNFLTY frames, video packets)
- `firmware/`: Arduino program
- `config/`, `scripts/`, `tests/`, `docs/`

## Mapping profiles
Profiles are JSON files in `config/profiles/`. Each maps raw inputs (`axis_1`, `button_0`,
`key_w`) to action names (`surge`, `arm`, `pump_a_on`), with optional invert, scale, trigger
and per-axis dead-zone. A profile that lists a controller name under `"controllers"` loads
automatically when that controller connects. Edits apply without restarting. The Bindings tab
in the GUI edits profiles, with a learn mode and conflict warnings.

## Ports
| Port | Protocol | Purpose |
|---|---|---|
| 14550 | UDP | MAVLink |
| 9100 | TCP | MNFLTY payload frames |
| 8765 | TCP | Admin commands |
| 5600 | UDP | Video |

## Quick start (no hardware)
Open five terminals with the virtual environment active, then run:
```powershell
python scripts\fake_vehicle.py
python -m bottomside.admin_server
python -m bottomside.mnflty_bridge --simulate
python -m bottomside.camera_streamer
python -m gcs
```
You should see four moving camera tiles, green status rows, and telemetry updating. Press
`F1` or click ARM to arm; `Z`/`X` move gripper A; `B`/`N` switch pump A.

## Documentation
Build with `python -m sphinx -b html docs docs\_build\html`, then open
`docs\_build\html\index.html`. It contains one page per phase (design choices, reasoning,
limitations) and an API reference.

## Troubleshooting
- `ModuleNotFoundError: gcs` or `tether`: activate the virtual environment and rerun
  `python -m pip install -e ".[dev,docs]"`.
- pygame fails to install: you are probably on Python 3.13 or newer; use 3.12.
- `WinError 10048` or `10013` on a port: another program holds it. Close old terminals, or
  run `Get-Process python | Stop-Process -Force`.
- A key or button does nothing: it is not bound in the active profile (see Bindings tab).
- Admin shows "connection refused": start `python -m bottomside.admin_server` first.
- Projects inside OneDrive can cause lock-file and cache errors; use a folder outside it.

## Known limitations
- Not yet tested on a real ArduSub vehicle or real payload hardware.
- Payload state is acknowledged, not sensed (the protocol has no sensor feedback).
- The keyboard is read globally (pynput), so keys pressed in other windows count.
- The admin token is a shared secret over plain TCP; use only on a private tether.
- Video latency is relative; absolute latency needs synchronised clocks.

## Safety notes
- Neutral commands are sent when input or the vehicle heartbeat is lost.
- Payloads stop by themselves after their run time, and the Arduino stops everything after
  3 s without a host frame.
- Not yet verified on real vehicle hardware: test with thrusters and pumps disconnected first.