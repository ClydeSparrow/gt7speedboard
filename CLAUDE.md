# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

SpeedBoard for GT7 is a PyQt6 telemetry dashboard for Gran Turismo 7. It receives encrypted UDP telemetry from a PlayStation, decrypts it, and shows it on three screens: Home, Drive (while racing) and Review (after it). Every valid lap is saved, and the best one for the track and car becomes the target.

## Running Applications

```bash
uv run python speedboard.py                  # The app: Home, Drive and Review
uv run python speedboard.py --replay FILE --data FOLDER   # Replay; settings and laps stay in FOLDER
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

Python 3.14, managed by uv (`pyproject.toml`, `uv.lock`). Runtime: PyQt6, pycryptodome, wakepy. Dev group: pytest, pyinstaller, pillow.

## Building Executables

Not on the work laptop: company policy blocks packaged apps there. Elsewhere, PyInstaller with platform-specific spec files:

```bash
uv run pyinstaller gt7speedboard-mac.spec          # macOS
uv run pyinstaller gt7speedboard-windows.spec      # Windows
# Same pattern for graphicallapcomparison-* and gt7playbackserver-*
```

## Architecture

### Data Flow

1. `GT7TelemetryReceiver` (background thread) receives encrypted UDP packets on port 33740, sends heartbeat to port 33739
2. Packets decrypted with salsa20 (`sb/crypt.py`), parsed into `Point` objects (344 bytes → ~90 fields; 296-byte packets from old files leave the extended fields `None`)
3. `MainWindow.take_packets()` (`sb/ui/app.py`) takes the waiting packets on a timer and passes them to `Pitwall.process()`
4. `RaceSession.process()` holds all race logic and reports events to its `RaceListener` (`Pitwall`)
5. `MainWindow.refresh()` asks for the current view at most 30 times a second, and the screen repaints if it changed

### Race Engine (`sb/race/`)

Must not import PyQt6, directly or indirectly (`tests/test_qt_free.py` checks it). Interface code belongs in the listener.

- **`session.py`** — `RaceSession`: `process()`, `state()`, `new_session()`, `set_reference_lap()`, `set_lap_rejected()`. Fills packet gaps, starts a new session when the car or a recognised track changes. Recognising a track for the first time keeps all laps
- **`listener.py`** — `RaceListener` protocol: driven points, completed laps, new session, new track, lost packets
- **`state.py`** — `RaceState`: snapshot for an interface (driving state, connection age, pit, position, fuel, target lap, time difference)
- **`data.py`** — `RuntimeData`: laps and values that the parts of the session share
- **`lap_tracker.py`** — lap storage, validity, best lap, lap progress
- **`fuel.py`** — fuel per lap
- **`pit.py`** — `PitDetector`: pit stop from entry to exit
- **`stints.py`** — `StintLog`: stints with tyre change and fuel added, fuel and tyre figures per lap
- **`target.py`** — `TargetLap`: chooses between the best session lap and an external reference lap. Coaching uses it
- **`track_follower.py`** — reports recognised tracks; `TrackSource` is what it needs from a detector
- **`config.py`** — `RaceConfig`: constants with defaults

### Core Modules

- **`sb/gt7telepoint.py`** — `Point` class: single telemetry packet with position, velocity, rotation, car state, tyre temps, fuel, inputs
- **`sb/laps.py`** — `Lap` class: sequences of Points, lap loading from files, closest point matching, lap times
- **`sb/gt7telemetryreceiver.py`** — UDP receiver thread, heartbeat, recording to .gt7 files
- **`sb/trackdetector.py`** — Identifies track by comparing racing line to pre-loaded .gt7track files in `tracks/`. Runs in a thread, or in the caller with `TrackDetector(synchronous=True)` for repeatable replays
- **`sb/helpers.py`** — `msToTime()`, `logPrint()`, car ID lookup from CSV

### App (`speedboard.py`, `sb/ui/`)

- `app.py` `MainWindow`: window, keys, timers. `pitwall.py` `Pitwall`: connects `RaceSession`, tips, `LapKeeper` and the library
- Each screen has Qt-free logic and a painted widget: `drive_view.py`/`drive.py`, `report.py`/`review.py`, `fuel_tyres.py`, `home.py`
- Shared colours and `ScreenPainter` in `theme.py`; red is reserved for braking. Screens are painted in 1512x945 design units
- `sb/analysis/track_corners.py` `corners_of_track()`: fixed corners of a track from its `.gt7track` file, so numbers are the same in every session. `AnchoredComparer` gets them and only takes the start and end of each corner from the anchor lap. Without them (unknown track, incomplete lap) corners come from the driven line (`segment_corners()`)
- `sb/analysis/sections.py` `SectionStudy`: from five usable laps on, compares each corner with a good lap in that corner instead of the best lap. Used for the tips of Drive (on the worker) and the possible lap in Review (`possible_lap.py`)
- `sb/ui/saved_session.py` `SessionLoader`: loads an earlier session only when the driver opens it on Home. Its laps count for tips and the possible lap on the same track in the same car
- `sb/ui/engineer.py` `Engineer` (Qt-free) decides what is said and when: urgent calls, tips that end as the countdown begins, news on a calm stretch, nothing under braking. `corner_watch.py` `CornerWatch` times each corner that got a tip, for the praise. Sentences are in `phrases.py`; `voice.py` `SystemVoice` runs the macOS `say` command. Only `speedboard.py` passes a voice, so tests and scripts stay silent
- `sb/lap_library.py` stores every valid lap; library work runs on the `Background` worker, never on the UI thread
- Tests and scripts must use `--data` or a temporary folder, never the default library

### File Formats

All telemetry stored as encrypted packets, 344 bytes (heartbeat `~`) or 296 bytes (old files); one file can mix both, so read them with `iterPackets()` (`sb/packets.py`):
- `.gt7` — Raw telemetry stream (may include paused/menu data)
- `.gt7lap` — Single lap with boundary packets for accurate timing
- `.gt7laps` — Multiple laps without duplicate boundaries
- `.gt7track` — Sparse track shape (max 50m between points)

See `file_formats.md` for detailed specs.

## Common Patterns

- Time stored as milliseconds, formatted with `msToTime()`; distances in meters, speeds in km/h
- `logPrint()` adds file:line:function context to print output
- Car lookup via `cars.csv`/`makers.csv` with macOS bundle path fallback
- Tests live in `tests/`; run with `uv run pytest`

## Communication Protocol

- PlayStation IP required; heartbeat `~` (requests 344-byte packets) sent every 10s to keep connection alive
- Packets arrive at ~60 FPS (~59.94 Hz, see `indexToTime()`)
- Salsa20 decryption with key in `sb/crypt.py`
