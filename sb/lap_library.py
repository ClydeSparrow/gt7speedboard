"""Saved laps by track and car, with the fastest one ready to load as the target.

Threading: every public method may be called from any thread. Nothing mutable is shared; each call opens
its own SQLite connection. A lap file is written before the index is touched, so readers wait at most for
one short index transaction. `add()`, `load()` and `load_best()` read or write megabytes and belong on a
worker thread. Do not change a lap's points while `add()` runs.

Crash safety: a lap counts as stored once its index row is committed, and that happens after its file is
complete. A crash can only leave files without a row; they are reported in `problems` and never deleted.
"""

import hashlib
import json
import logging
import os
import re
import sqlite3
import struct
import sys
import tempfile
import unicodedata
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from sb.gt7telepoint import Point
from sb.laps import Lap
from sb.packets import CorruptTelemetryError, iterPackets

APP_DIRECTORY = "GT7 SpeedBoard"
LAPS_DIRECTORY = "laps"
INDEX_NAME = "index.sqlite3"
LAP_SUFFIX = ".gt7lap"
PARTIAL_SUFFIX = ".partial"
# Every full track name is "<place> - <layout>". While detection is running, TrackDetector.getTrack()
# returns a message or the place alone, and neither contains this.
LAYOUT_SEPARATOR = " - "
GEAR_FIELDS = tuple(f"gear_{number}" for number in range(1, 9))
FINGERPRINT_FORMAT = struct.Struct("<i3f")
FINGERPRINT_LENGTH = 32
MAX_SLUG_LENGTH = 60
BUSY_TIMEOUT_S = 10.0

# Append only: entry N upgrades an index from version N to N + 1, so never edit a released entry.
# New columns must allow NULL, both for existing rows and for older app versions that do not fill them.
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    ("""
CREATE TABLE IF NOT EXISTS laps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track TEXT NOT NULL,
    car_id INTEGER NOT NULL,
    time_ms NUMERIC NOT NULL,
    driven_at TEXT NOT NULL,
    session_id TEXT NOT NULL,
    total_laps INTEGER NOT NULL,
    start_fuel REAL NOT NULL,
    end_fuel REAL NOT NULL,
    fuel_capacity REAL NOT NULL,
    top_speed REAL NOT NULL,
    gear_ratios TEXT NOT NULL,
    estimated_top_speed INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    fingerprint TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    checksum TEXT NOT NULL,
    has_preceding INTEGER NOT NULL,
    has_following INTEGER NOT NULL
)""",
     "CREATE INDEX IF NOT EXISTS laps_by_time ON laps (track, car_id, time_ms)"),
    ("ALTER TABLE laps ADD COLUMN fuel_used REAL",
     "ALTER TABLE laps ADD COLUMN tyre_temp_average TEXT",
     "ALTER TABLE laps ADD COLUMN tyre_temp_peak TEXT",
     "ALTER TABLE laps ADD COLUMN tyre_age_laps INTEGER",
     "ALTER TABLE laps ADD COLUMN end_position INTEGER",
     "ALTER TABLE laps ADD COLUMN tyre_label TEXT"),
)

logger = logging.getLogger(__name__)


class LapLibraryError(Exception):
    pass


class LapNotStorableError(LapLibraryError):
    """The lap or its track name does not qualify; trying again will not help."""


class LapNotSavedError(LapLibraryError):
    """Writing failed, for example because the disk is full; the same call may be repeated."""


class LapUnreadableError(LapLibraryError):
    pass


class LapNotFoundError(LapLibraryError):
    pass


class LapOrder(Enum):
    FASTEST = "time_ms, id"
    NEWEST = "driven_at DESC, id DESC"
    OLDEST = "driven_at, id"


@dataclass(frozen=True)
class CarSetup:
    """The setup parts visible in telemetry. Equal values do not prove that the whole setup is equal."""

    gear_ratios: tuple[float, ...]
    estimated_top_speed: int

    @classmethod
    def from_point(cls, point: Point) -> CarSetup:
        return cls(tuple(getattr(point, gear) for gear in GEAR_FIELDS), point.estimated_top_speed)


class PerTyre(NamedTuple):
    front_left: float
    front_right: float
    rear_left: float
    rear_right: float


@dataclass(frozen=True, kw_only=True)
class LapExtras:
    """Values the caller knows or computes. None means unknown, also for laps saved before a field existed."""

    fuel_used: float | None = None  # same unit as `start_fuel`; differs from start - end after refuelling
    tyre_temp_average: PerTyre | None = None
    tyre_temp_peak: PerTyre | None = None
    tyre_age_laps: int | None = None
    end_position: int | None = None
    tyre_label: str | None = None  # typed by the user, because telemetry does not report the compound


@dataclass(frozen=True, kw_only=True)
class LapRecord(LapExtras):
    id: int
    track: str
    car_id: int
    time_ms: float
    driven_at: datetime
    session_id: str
    total_laps: int
    start_fuel: float
    end_fuel: float
    fuel_capacity: float
    top_speed: float
    gear_ratios: tuple[float, ...]
    estimated_top_speed: int
    rejected: bool
    fingerprint: str
    file_name: str
    size_bytes: int
    checksum: str
    has_preceding: bool
    has_following: bool

    @property
    def is_race(self) -> bool:
        return self.total_laps > 0

    @property
    def setup(self) -> CarSetup:
        return CarSetup(self.gear_ratios, self.estimated_top_speed)


@dataclass(frozen=True)
class LapQuery:
    track: str | None = None
    car_id: int | None = None
    session_id: str | None = None
    include_rejected: bool = True
    order: LapOrder = LapOrder.FASTEST


@dataclass(frozen=True)
class SessionSummary:
    """Laps of one session on one track in one car. `best_time_ms` ignores rejected laps."""

    session_id: str
    track: str
    car_id: int
    last_driven_at: datetime
    lap_count: int
    best_time_ms: float | None


@dataclass(frozen=True)
class LibraryTotals:
    lap_count: int
    rejected_count: int
    size_bytes: int


@dataclass(frozen=True)
class LibraryProblems:
    """What was ignored on opening. Nothing listed here was deleted."""

    partial_files: tuple[Path, ...] = ()
    files_without_row: tuple[Path, ...] = ()
    rows_without_file: tuple[LapRecord, ...] = ()
    wrong_size_files: tuple[LapRecord, ...] = ()
    damaged_index: Path | None = None

    def __bool__(self) -> bool:
        return any(getattr(self, field.name) for field in fields(self))

    def summary(self) -> str:
        found = {field.name: getattr(self, field.name) for field in fields(self)}
        return ", ".join(f"{name}: {len(v) if isinstance(v, tuple) else v}" for name, v in found.items() if v)


@dataclass(frozen=True)
class _StoredFile:
    name: str
    size_bytes: int
    checksum: str


def default_directory(
    platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> Path:
    home = home or Path.home()
    if platform == "darwin":
        base = home / "Library" / "Application Support"
    elif platform == "win32":
        base = Path(env.get("APPDATA") or home / "AppData" / "Roaming")
    else:
        base = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / APP_DIRECTORY / LAPS_DIRECTORY


def is_recognised_track(name: str | None) -> bool:
    return name is not None and LAYOUT_SEPARATOR in name


def _normal_name(track: str) -> str:
    # "ü" has two Unicode spellings, and the track files' names may arrive in either
    return unicodedata.normalize("NFC", track)


def _slug(track: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", track).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", ascii_name).strip("-")[:MAX_SLUG_LENGTH]


def _fingerprint(lap: Lap) -> str:
    """Identify the driving, not the bytes: a replayed recording may be encrypted differently."""
    digest = hashlib.sha256()
    for p in lap.points:
        digest.update(FINGERPRINT_FORMAT.pack(p.package_id, p.position_x, p.position_y, p.position_z))
    return digest.hexdigest()[:FINGERPRINT_LENGTH]


def _boundaries(lap: Lap) -> tuple[Point | None, Point | None]:
    """Boundary packets that `loadLaps()` can tell apart from the lap; it would merge any others into it."""
    before, after = lap.preceeding, lap.following
    if before is not None and before.current_lap != lap.points[0].current_lap - 1:
        before = None
    if after is not None and after.current_lap != lap.points[-1].current_lap + 1:
        after = None
    return before, after


def _require_storable(lap: Lap, track: str | None) -> None:
    if not is_recognised_track(track):
        raise LapNotStorableError(f"Track is not recognised yet: {track!r}")
    if not lap.valid or len(lap.points) < 2:
        raise LapNotStorableError("Only valid, completed laps are stored")
    if lap.time is None or lap.time <= 0:
        raise LapNotStorableError(f"Lap has no lap time: {lap.time!r}")


class _LapFiles:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def write(self, name: str, content: bytes) -> _StoredFile:
        descriptor, partial_name = tempfile.mkstemp(suffix=PARTIAL_SUFFIX, dir=self.directory)
        partial = Path(partial_name)
        try:
            with open(descriptor, "wb") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(partial, self.directory / name)
        except OSError:
            partial.unlink(missing_ok=True)
            raise
        self._sync_directory()
        return _StoredFile(name, len(content), hashlib.sha256(content).hexdigest())

    def _sync_directory(self) -> None:
        if os.name != "posix":
            return
        descriptor = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def size(self, record: LapRecord) -> int | None:
        try:
            return (self.directory / record.file_name).stat().st_size
        except OSError:
            return None

    def is_usable(self, record: LapRecord) -> bool:
        return self.size(record) == record.size_bytes

    def read(self, record: LapRecord) -> Lap:
        try:
            content = (self.directory / record.file_name).read_bytes()
            if hashlib.sha256(content).hexdigest() != record.checksum:
                raise LapUnreadableError(f"{record.file_name} has changed since it was saved")
            points = [Point(plain, raw) for raw, plain in iterPackets(content)]
        except (OSError, CorruptTelemetryError) as error:
            raise LapUnreadableError(f"{record.file_name}: {error}") from error
        # Not loadLaps(): it judges validity by a fixed distance and guesses the time of a lap without `following`
        before = points.pop(0) if record.has_preceding else None
        after = points.pop() if record.has_following else None
        return Lap(record.time_ms, points, valid=True, following=after, preceeding=before)


class _LapIndex:
    def __init__(self, path: Path) -> None:
        self.path = path

    def prepare(self) -> Path | None:
        """Create or upgrade the index if needed. A damaged one is moved aside; its new path is returned."""
        try:
            self._upgrade()
            return None
        except sqlite3.OperationalError:  # locked or no access: not damaged
            raise
        except sqlite3.DatabaseError:
            aside = self.path.with_name(f"{self.path.name}.damaged-{datetime.now(UTC):%Y%m%dT%H%M%S%f}")
            os.replace(self.path, aside)
            self._upgrade()
            return aside

    def _upgrade(self) -> None:
        with self._transaction() as db:
            db.execute("BEGIN IMMEDIATE")  # all steps or none, and only one process upgrades
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for statements in MIGRATIONS[version:]:
                for statement in statements:
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {max(version, len(MIGRATIONS))}")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_S)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def insert(self, values: Mapping[str, object]) -> LapRecord:
        """Add a row. For a known lap, only replace its file details."""
        columns = ", ".join(values)
        marks = ", ".join(f":{name}" for name in values)
        with self._transaction() as db:
            row = db.execute(
                f"INSERT INTO laps ({columns}) VALUES ({marks}) ON CONFLICT (fingerprint) DO UPDATE SET "
                "file_name = excluded.file_name, size_bytes = excluded.size_bytes, checksum = excluded.checksum, "
                "has_preceding = excluded.has_preceding, has_following = excluded.has_following RETURNING *",
                values,
            ).fetchone()
        return _to_record(row)

    def select(self, order: LapOrder = LapOrder.FASTEST, **conditions: object) -> list[LapRecord]:
        where = " AND ".join(f"{name} = :{name}" for name in conditions) or "TRUE"
        with self._transaction() as db:
            rows = db.execute(f"SELECT * FROM laps WHERE {where} ORDER BY {order.value}", conditions).fetchall()
        return [_to_record(row) for row in rows]

    def set_rejected(self, lap_id: int, rejected: bool) -> None:
        with self._transaction() as db:
            changed = db.execute("UPDATE laps SET rejected = ? WHERE id = ?", (rejected, lap_id)).rowcount
        if not changed:
            raise LapNotFoundError(f"No lap with id {lap_id}")

    def set_tyre_label(self, lap_ids: Collection[int], label: str | None) -> None:
        with self._transaction() as db:
            for lap_id in lap_ids:
                if not db.execute("UPDATE laps SET tyre_label = ? WHERE id = ?", (label, lap_id)).rowcount:
                    raise LapNotFoundError(f"No lap with id {lap_id}")

    def delete(self, lap_id: int) -> None:
        with self._transaction() as db:
            db.execute("DELETE FROM laps WHERE id = ?", (lap_id,))


def _to_record(row: sqlite3.Row) -> LapRecord:
    known = {field.name for field in fields(LapRecord)}
    values = {name: row[name] for name in row.keys() if name in known}  # a newer app may have added columns
    values["driven_at"] = datetime.fromisoformat(values["driven_at"])
    values["gear_ratios"] = tuple(json.loads(values["gear_ratios"]))
    for temperatures in ("tyre_temp_average", "tyre_temp_peak"):
        if values[temperatures] is not None:
            values[temperatures] = PerTyre(*json.loads(values[temperatures]))
    for flag in ("rejected", "has_preceding", "has_following"):
        values[flag] = bool(values[flag])
    return LapRecord(**values)


def _telemetry_values(lap: Lap) -> dict[str, object]:
    first, last = lap.points[0], lap.points[-1]
    setup = CarSetup.from_point(first)
    return {
        "car_id": first.car_id,
        "time_ms": lap.time,
        "total_laps": first.total_laps,
        "start_fuel": first.current_fuel,
        "end_fuel": last.current_fuel,
        "fuel_capacity": first.fuel_capacity,
        "top_speed": lap.topSpeed(),
        "gear_ratios": json.dumps(setup.gear_ratios),
        "estimated_top_speed": setup.estimated_top_speed,
    }


def _extra_values(extras: LapExtras) -> dict[str, object]:
    values = {field.name: getattr(extras, field.name) for field in fields(LapExtras)}
    for name, value in values.items():
        if isinstance(value, PerTyre):
            values[name] = json.dumps(value)
    values["tyre_label"] = _clean_label(extras.tyre_label)
    return values


def _clean_label(label: str | None) -> str | None:
    return (label or "").strip() or None


def _summarise(laps: list[LapRecord]) -> SessionSummary:
    newest = laps[0]
    times = [lap.time_ms for lap in laps if not lap.rejected]
    return SessionSummary(
        newest.session_id, newest.track, newest.car_id, newest.driven_at, len(laps), min(times, default=None)
    )


class LapLibrary:
    def __init__(self, directory: Path, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._files = _LapFiles(directory)
        self._index = _LapIndex(directory / INDEX_NAME)
        self._clock = clock
        self.problems = self._find_problems(self._index.prepare())
        if self.problems:
            logger.warning("Lap library in %s ignored %s", directory, self.problems.summary())

    def add(
        self,
        lap: Lap,
        track: str,
        session_id: str,
        driven_at: datetime | None = None,
        extras: LapExtras = LapExtras(),
    ) -> LapRecord:
        """Store a valid lap. A lap that is already stored keeps its record, with its rejected flag and extras.

        Pass `driven_at` for a lap that waited for its track to be recognised.
        """
        _require_storable(lap, track)
        try:
            fingerprint = _fingerprint(lap)
            known = self._index.select(fingerprint=fingerprint)
            if known and self._files.is_usable(known[0]):
                return known[0]
            return self._store(lap, {
                "track": known[0].track if known else _normal_name(track),
                "driven_at": (driven_at or self._clock()).astimezone(UTC).isoformat(timespec="microseconds"),
                "session_id": session_id,
                "rejected": False,
                "fingerprint": fingerprint,
                **_extra_values(extras),
            })
        except (OSError, sqlite3.Error) as error:
            raise LapNotSavedError(f"Could not save the lap: {error}") from error

    def _store(self, lap: Lap, details: dict[str, object]) -> LapRecord:
        before, after = _boundaries(lap)
        content = b"".join(p.raw for p in (before, *lap.points, after) if p is not None)
        telemetry = _telemetry_values(lap)
        name = f"{_slug(details['track'])}_{telemetry['car_id']}_{details['fingerprint']}{LAP_SUFFIX}"
        stored = self._files.write(name, content)
        return self._index.insert({
            **details,
            **telemetry,
            "file_name": stored.name,
            "size_bytes": stored.size_bytes,
            "checksum": stored.checksum,
            "has_preceding": before is not None,
            "has_following": after is not None,
        })

    def best(self, track: str, car_id: int) -> LapRecord | None:
        return next(iter(self.laps(LapQuery(track, car_id, include_rejected=False))), None)

    def load_best(self, track: str, car_id: int) -> tuple[LapRecord, Lap] | None:
        """The fastest lap that is not rejected and can be read."""
        for record in self.laps(LapQuery(track, car_id, include_rejected=False)):
            try:
                return record, self.load(record)
            except LapUnreadableError as error:
                logger.warning("Trying the next best lap: %s", error)
        return None

    def load(self, record: LapRecord) -> Lap:
        return self._files.read(record)

    def laps(self, query: LapQuery = LapQuery()) -> list[LapRecord]:
        conditions = {
            "track": None if query.track is None else _normal_name(query.track),
            "car_id": query.car_id,
            "session_id": query.session_id,
            "rejected": None if query.include_rejected else False,
        }
        given = {name: value for name, value in conditions.items() if value is not None}
        return [r for r in self._index.select(query.order, **given) if self._files.is_usable(r)]

    def recent_sessions(self, limit: int = 20) -> list[SessionSummary]:
        groups: dict[tuple[str, str, int], list[LapRecord]] = {}
        for record in self.laps(LapQuery(order=LapOrder.NEWEST)):
            groups.setdefault((record.session_id, record.track, record.car_id), []).append(record)
        return [_summarise(laps) for laps in list(groups.values())[:limit]]

    def reject(self, lap_id: int) -> None:
        self._index.set_rejected(lap_id, True)

    def unreject(self, lap_id: int) -> None:
        self._index.set_rejected(lap_id, False)

    def set_tyre_label(self, lap_ids: Collection[int], label: str | None) -> None:
        """Label all given laps, or none if one of them does not exist. A blank label clears it."""
        self._index.set_tyre_label(lap_ids, _clean_label(label))

    def delete(self, lap_id: int) -> None:
        """Delete the lap and its file for good. If the file cannot be deleted, the lap stays."""
        for record in self._index.select(id=lap_id):
            (self._files.directory / record.file_name).unlink(missing_ok=True)
            self._index.delete(lap_id)
            return
        raise LapNotFoundError(f"No lap with id {lap_id}")

    def totals(self) -> LibraryTotals:
        laps = self.laps()
        return LibraryTotals(len(laps), sum(r.rejected for r in laps), sum(r.size_bytes for r in laps))

    def _find_problems(self, damaged_index: Path | None) -> LibraryProblems:
        records = self._index.select()
        known = {record.file_name for record in records}
        directory = self._files.directory
        sizes = [(record, self._files.size(record)) for record in records]
        return LibraryProblems(
            partial_files=tuple(sorted(directory.glob(f"*{PARTIAL_SUFFIX}"))),
            files_without_row=tuple(sorted(p for p in directory.glob(f"*{LAP_SUFFIX}") if p.name not in known)),
            rows_without_file=tuple(record for record, size in sizes if size is None),
            wrong_size_files=tuple(r for r, size in sizes if size is not None and size != r.size_bytes),
            damaged_index=damaged_index,
        )
