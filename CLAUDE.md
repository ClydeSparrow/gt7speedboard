# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

SpeedBoard for GT7 is a PyQt6 telemetry dashboard for Gran Turismo 7. It receives encrypted UDP telemetry from a PlayStation, decrypts it, and displays real-time racing data through a component-based dashboard system.

## Running Applications

```bash
uv run python speedboard.py                  # New app: Home, Drive and Review
uv run python speedboard.py --replay FILE --data FOLDER   # Replay; settings and laps stay in FOLDER
uv run python "SpeedBoard for GT7.py"       # Old dashboard (requires PlayStation IP or playback server)
uv run python gt7playbackserver.py           # Virtual PS server replaying recorded telemetry (use 127.0.0.1)
uv run python graphicallapcomparison.py      # Visual lap comparison tool
uv run python gt7tocsv.py                    # Export telemetry to CSV
uv run python gt7toxl.py                     # Export telemetry to Excel
uv run python laptotrack.py                  # Convert lap data to track format
```

## Dependencies

```bash
uv sync
```

Python 3.14, managed by uv (`pyproject.toml`, `uv.lock`). Runtime: PyQt6, pycryptodome, wakepy, requests. Dev group: pytest, pyinstaller, pillow.

## Building Executables

PyInstaller with platform-specific spec files:

```bash
uv run pyinstaller gt7speedboard-mac.spec          # macOS
uv run pyinstaller gt7speedboard-windows.spec      # Windows
# Same pattern for graphicallapcomparison-* and gt7playbackserver-*
```

## Architecture

### Data Flow

1. `GT7TelemetryReceiver` (background thread) receives encrypted UDP packets on port 33740, sends heartbeat to port 33739
2. Packets decrypted with salsa20 (`sb/crypt.py`), parsed into `Point` objects (344 bytes → ~90 fields; 296-byte packets from old files leave the extended fields `None`)
3. Points queued to main thread via Qt signal
4. `MainWindow.updateDisplay()` passes each packet to `RaceSession.process()`, which holds all race logic
5. The session updates `RuntimeData` and reports events to its `RaceListener` (`MainWindow`), which passes them on to the components
6. Components read `RuntimeData` and update their PyQt6 widgets

### Race Engine (`sb/race/`)

Must not import PyQt6, directly or indirectly (`tests/test_qt_free.py` checks it). Interface code belongs in the listener.

- **`session.py`** — `RaceSession`: `process()`, `state()`, `new_session()`, `set_reference_lap()`, `mark_pit_stop()`. Fills packet gaps, starts a new session when the car or a recognised track changes. Recognising a track for the first time keeps all laps
- **`listener.py`** — `RaceListener` protocol: component callbacks plus events for the window
- **`state.py`** — `RaceState`: snapshot for an interface (driving state, connection age, pit, position, fuel, target lap, time difference)
- **`data.py`** — `RuntimeData`: laps, closest points and fuel values the components read
- **`lap_tracker.py`** — lap storage, validity, best/median lap, lap progress; **`circuit_experience.py`** — its special lap rules
- **`fuel.py`** — fuel per lap, laps since the last stop
- **`pit.py`** — `PitDetector`: pit stop from entry to exit. The `pitStop` callback only fires at the exit
- **`stints.py`** — `StintLog`: stints with tyre change and fuel added, fuel and tyre figures per lap
- **`target.py`** — `TargetLap`: chooses between the best session lap and an external reference lap. Coaching uses it
- **`track_follower.py`** — reports recognised tracks; `TrackSource` is what it needs from a detector
- **`config.py`** — `RaceConfig`: constants with defaults, inherited by `Configuration`

### Core Modules

- **`sb/gt7telepoint.py`** — `Point` class: single telemetry packet with position, velocity, rotation, car state, tyre temps, fuel, inputs
- **`sb/laps.py`** — `Lap` class: sequences of Points, lap loading from files, closest point matching, brake detection, lap times
- **`sb/gt7telemetryreceiver.py`** — UDP receiver thread, heartbeat, recording to .gt7 files
- **`sb/configuration.py`** — `Configuration` class: all settings persisted via QSettings
- **`sb/trackdetector.py`** — Identifies track by comparing racing line to pre-loaded .gt7track files in `tracks/`. Runs in a thread, or in the caller with `TrackDetector(synchronous=True)` for repeatable replays
- **`sb/dash.py`** — `DashMaker`: builds dashboard screens from layout JSON, manages keyboard shortcuts and screen switching
- **`sb/worker.py`** — `Worker` (QRunnable for async), also importable from `sb.helpers`
- **`sb/helpers.py`** — `msToTime()`, `logPrint()`, car ID lookup from CSV

### New App (`speedboard.py`, `sb/ui/`)

- `app.py` `MainWindow`: window, keys, timers. `pitwall.py` `Pitwall`: connects `RaceSession`, tips, `LapKeeper` and the library
- Each screen has Qt-free logic and a painted widget: `drive_view.py`/`drive.py`, `report.py`/`review.py`, `fuel_tyres.py`, `home.py`
- Shared colours and `ScreenPainter` in `theme.py`; red is reserved for braking. Screens are painted in 1512x945 design units
- `sb/lap_library.py` stores every valid lap; library work runs on the `Background` worker, never on the UI thread
- Tests and scripts must use `--data` or a temporary folder, never the default library

### Component System

All dashboard widgets live in `sb/components/` and follow this pattern:

- Inherit from `Component` base class (`sb/component.py`)
- Constructor receives `(cfg, data, callbacks)` — Configuration, RuntimeData, Callbacks
- Return PyQt6 widget via `getWidget()` or `getTitledWidget()`
- Receive telemetry through lifecycle callbacks: `addPoint()`, `completedLap()`, `newSession()`, `newTrack()`, `maybeNewTrack()`, `pitStop()`, `leftCircuit()`
- Optional keyboard actions via static `actions()` method
- Registered in `componentLibrary` dict (referenced by layout JSON)

### Layout System

JSON files in `layouts/` define screen arrangements:
- Nested lists alternate between horizontal and vertical layouts
- Each element has `component` key referencing a name in `componentLibrary`
- Optional keys: `shortcut` (page switching), `actions` (key→method mapping), `stretch`, `title`, `fontScale`
- See `layouts/Default Layout.sblayout` for reference

### File Formats

All telemetry stored as encrypted packets, 344 bytes (heartbeat `~`) or 296 bytes (old files); one file can mix both, so read them with `iterPackets()` (`sb/packets.py`):
- `.gt7` — Raw telemetry stream (may include paused/menu data)
- `.gt7lap` — Single lap with boundary packets for accurate timing
- `.gt7laps` — Multiple laps without duplicate boundaries
- `.gt7track` — Sparse track shape (max 50m between points)

See `file_formats.md` for detailed specs.

## Common Patterns

- Colors defined centrally in `Configuration`, applied via QPalette
- Time stored as milliseconds, formatted with `msToTime()`; distances in meters, speeds in km/h
- Async work uses `QThreadPool` with `Worker` helper from `sb/helpers.py`
- `logPrint()` adds file:line:function context to print output
- Car lookup via `cars.csv`/`makers.csv` with macOS bundle path fallback
- No `__init__.py` in `sb/` — modules imported directly
- Tests live in `tests/`; run with `uv run pytest`

## Communication Protocol

- PlayStation IP required; heartbeat `~` (requests 344-byte packets) sent every 10s to keep connection alive
- Packets arrive at ~60 FPS (~59.94 Hz, see `indexToTime()`)
- Salsa20 decryption with key in `sb/crypt.py`
