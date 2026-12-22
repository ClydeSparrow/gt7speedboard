import dataclasses
import os
import sqlite3
import threading
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from sb.gt7telepoint import Point
from sb import lap_library
from sb.lap_library import (
    CarSetup,
    LapExtras,
    LapLibrary,
    LapNotFoundError,
    LapNotSavedError,
    LapNotStorableError,
    LapOrder,
    LapQuery,
    PerTyre,
    default_directory,
)
from sb.laps import Lap, loadLap
from sb.packets import iterPackets

FIXTURES = Path(__file__).parent / "fixtures"
MONZA = "Autodromo Nazionale Monza - Full Course"
NORDSCHLEIFE = "Nürburgring - Nordschleife"
CAR = 3450
NOON = datetime(2026, 1, 1, 12, tzinfo=UTC)


def _packets(name: str) -> list[tuple[bytes, bytes]]:
    return list(iterPackets((FIXTURES / name).read_bytes()))


BASE = _packets("base.gt7lap")
TILDE = _packets("tilde_corner.gt7lap")


def _point(lap_number: int, package_id: int, last_lap: int = -1, source: tuple[bytes, bytes] = BASE[0]) -> Point:
    raw, plain = source
    point = Point(plain, raw)
    point.current_lap, point.package_id, point.last_lap = lap_number, package_id, last_lap
    point.recreatePackage()
    return point


def _lap(time: int = 90_000, start: int = 100, number: int = 5) -> Lap:
    points = [_point(number, start + i) for i in range(1, 4)]
    return Lap(time, points, following=_point(number + 1, start + 4, time), preceeding=_point(number - 1, start))


EXTRAS = LapExtras(
    fuel_used=5.6,
    tyre_temp_average=PerTyre(70.5, 71.5, 80.5, 81.5),
    tyre_temp_peak=PerTyre(90.0, 91.0, 100.0, 101.0),
    tyre_age_laps=3,
    end_position=8,
    tyre_label="RM",
)


def _extras_of(record: LapExtras) -> LapExtras:
    return LapExtras(**{field.name: getattr(record, field.name) for field in dataclasses.fields(LapExtras)})


def _raw(points: list[Point]) -> list[bytes]:
    return [bytes(p.raw) for p in points]


@pytest.fixture
def library(tmp_path: Path) -> LapLibrary:
    return LapLibrary(tmp_path / "laps", clock=lambda: NOON)


def test_should_return_same_lap_after_saving_in_mixed_packet_sizes(library: LapLibrary) -> None:
    lap = _lap()
    lap.points = [Point(plain, raw) for raw, plain in TILDE + BASE]
    lap.preceeding, lap.following = _point(0, 1), _point(2, 9, 90_000)

    record = library.add(lap, MONZA, "s1")
    loaded = library.load(record)

    assert _raw([loaded.preceeding, *loaded.points, loaded.following]) == _raw(
        [lap.preceeding, *lap.points, lap.following]
    )


@pytest.mark.parametrize(("before", "after"), [
    pytest.param(5, 6, id="previous race ended in the same lap number"),
    pytest.param(4, 5, id="lap number does not advance in circuit experience"),
])
def test_should_keep_boundary_with_unexpected_lap_number_out_of_lap(
    library: LapLibrary, tmp_path: Path, before: int, after: int
) -> None:
    lap = _lap()
    lap.preceeding, lap.following = _point(before, 100), _point(after, 104, 90_000)

    record = library.add(lap, MONZA, "s1")

    assert (library.load(record).time, len(library.load(record).points)) == (90_000, 3)
    assert len(loadLap(str(tmp_path / "laps" / record.file_name)).points) == 3


def test_should_keep_lap_valid_when_its_ends_are_far_apart(library: LapLibrary) -> None:
    lap = _lap()
    lap.points[-1].position_x += 25  # beyond the fixed 20 m in loadLaps(), but the app's limit is a setting
    lap.points[-1].recreatePackage()

    assert library.load(library.add(lap, MONZA, "s1")).valid


def test_should_describe_lap_from_its_telemetry(library: LapLibrary) -> None:
    lap = _lap()
    lap.points[1].car_speed = 250.0
    lap.points[-1].current_fuel = 42.0

    record = library.add(lap, MONZA, "s1")

    first = lap.points[0]
    assert (record.track, record.car_id, record.time_ms, record.driven_at) == (MONZA, CAR, 90_000, NOON)
    assert (record.start_fuel, record.end_fuel, record.top_speed) == (first.current_fuel, 42.0, 250.0)
    assert record.is_race
    assert record.setup == CarSetup.from_point(first)


def test_should_pick_fastest_lap_of_same_track_and_car_that_is_not_rejected(library: LapLibrary) -> None:
    cut, clean, slow = (library.add(_lap(time, start), MONZA, "s1") for time, start in
                        ((80_000, 100), (90_000, 200), (95_000, 300)))
    library.add(_lap(70_000, 400), MONZA + " - reversed", "s1")
    other_car = _lap(60_000, 500)
    other_car.points[0].car_id = CAR + 1
    library.add(other_car, MONZA, "s1")

    library.reject(cut.id)
    assert library.best(MONZA, CAR).id == clean.id

    library.unreject(cut.id)
    assert library.best(MONZA, CAR).id == cut.id


@pytest.mark.parametrize("track", ["Unknown track", "Multiple track candidates", "Nürburgring", "", None])
def test_should_refuse_track_that_is_not_fully_recognised(library: LapLibrary, track: str | None) -> None:
    with pytest.raises(LapNotStorableError):
        library.add(_lap(), track, "s1")


@pytest.mark.parametrize("change", [{"valid": False}, {"time": None}, {"time": -1}])
def test_should_refuse_lap_that_cannot_be_a_target(library: LapLibrary, change: dict[str, object]) -> None:
    lap = _lap()
    vars(lap).update(change)

    with pytest.raises(LapNotStorableError):
        library.add(lap, MONZA, "s1")


def test_should_store_late_lap_with_time_it_was_driven(library: LapLibrary) -> None:
    earlier = NOON - timedelta(minutes=5)

    assert library.add(_lap(), MONZA, "s1", driven_at=earlier).driven_at == earlier


def test_should_store_same_lap_once_and_keep_it_rejected(library: LapLibrary) -> None:
    library.reject(library.add(_lap(), MONZA, "s1").id)

    again = library.add(_lap(), MONZA, "s2")

    assert (again.session_id, again.rejected, library.totals().lap_count) == ("s1", True, 1)


def test_should_find_track_in_either_unicode_spelling(library: LapLibrary) -> None:
    library.add(_lap(), unicodedata.normalize("NFD", NORDSCHLEIFE), "s1")

    assert library.best(unicodedata.normalize("NFC", NORDSCHLEIFE), CAR).track == NORDSCHLEIFE


def test_should_use_plain_file_name_for_any_track(library: LapLibrary) -> None:
    record = library.add(_lap(), 'Nürburgring - 24h/GP: "wet" ..\\' + "x" * 300, "s1")

    assert record.file_name.startswith("Nurburgring-24h-GP-wet-x")
    assert record.file_name.replace("-", "").replace("_", "").removesuffix(".gt7lap").isalnum()
    assert len(record.file_name) < 120
    assert library.load(record).time == 90_000


def test_should_list_laps_in_requested_order(library: LapLibrary) -> None:
    for minutes, time in enumerate((90_000, 80_000, 85_000)):
        library.add(_lap(time, 100 * minutes), MONZA, "s1", NOON + timedelta(minutes=minutes))

    times = {order: [r.time_ms for r in library.laps(LapQuery(MONZA, CAR, order=order))] for order in LapOrder}

    assert times == {
        LapOrder.FASTEST: [80_000, 85_000, 90_000],
        LapOrder.NEWEST: [85_000, 80_000, 90_000],
        LapOrder.OLDEST: [90_000, 80_000, 85_000],
    }


def test_should_summarise_recent_sessions_without_rejected_best(library: LapLibrary) -> None:
    library.add(_lap(70_000, 100), MONZA, "old", NOON)
    library.add(_lap(90_000, 200), MONZA, "new", NOON + timedelta(days=1))
    cut = library.add(_lap(60_000, 300), MONZA, "new", NOON + timedelta(days=1, minutes=2))
    library.reject(cut.id)

    sessions = library.recent_sessions()

    assert [(s.session_id, s.lap_count, s.best_time_ms) for s in sessions] == [("new", 2, 90_000), ("old", 1, 70_000)]


def test_should_delete_only_requested_lap(library: LapLibrary, tmp_path: Path) -> None:
    gone, kept = library.add(_lap(start=100), MONZA, "s1"), library.add(_lap(start=200), MONZA, "s1")

    library.delete(gone.id)

    assert [r.id for r in library.laps()] == [kept.id]
    assert [p.name for p in (tmp_path / "laps").glob("*.gt7lap")] == [kept.file_name]


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_should_leave_no_trace_when_file_cannot_be_written(
    library: LapLibrary, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    def disk_full(*args: object) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(os, step, disk_full)
        with pytest.raises(LapNotSavedError):
            library.add(_lap(), MONZA, "s1")

    assert [p.name for p in (tmp_path / "laps").iterdir()] == ["index.sqlite3"]
    assert library.laps() == []


def test_should_report_unindexed_file_and_index_it_on_retry(
    library: LapLibrary, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(values: object) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(library._index, "insert", disk_full)
    with pytest.raises(LapNotSavedError):
        library.add(_lap(), MONZA, "s1")

    reopened = LapLibrary(tmp_path / "laps")
    assert (len(reopened.problems.files_without_row), reopened.laps()) == (1, [])

    reopened.add(_lap(), MONZA, "s1")
    assert not LapLibrary(tmp_path / "laps").problems


def test_should_fall_back_to_next_best_when_files_are_damaged(library: LapLibrary, tmp_path: Path) -> None:
    missing, short, altered, intact = (library.add(_lap(80_000 + i, 100 * i), MONZA, "s1") for i in range(4))
    directory = tmp_path / "laps"
    (directory / missing.file_name).unlink()
    (directory / short.file_name).write_bytes(b"short")
    content = bytearray((directory / altered.file_name).read_bytes())
    content[200] ^= 1
    (directory / altered.file_name).write_bytes(content)
    (directory / "tmp1.partial").write_bytes(b"half a lap")

    reopened = LapLibrary(directory)

    assert [r.id for r in reopened.problems.rows_without_file] == [missing.id]
    assert [r.id for r in reopened.problems.wrong_size_files] == [short.id]
    assert [p.name for p in reopened.problems.partial_files] == ["tmp1.partial"]
    assert [r.id for r in reopened.laps()] == [altered.id, intact.id]
    assert reopened.load_best(MONZA, CAR)[0].id == intact.id


def test_should_restore_lost_file_when_lap_is_added_again(library: LapLibrary, tmp_path: Path) -> None:
    first = library.add(_lap(), MONZA, "s1")
    (tmp_path / "laps" / first.file_name).unlink()

    assert library.add(_lap(), MONZA, "s2").id == first.id
    assert library.load_best(MONZA, CAR) is not None


def test_should_set_damaged_index_aside_and_keep_working(library: LapLibrary, tmp_path: Path) -> None:
    library.add(_lap(), MONZA, "s1")
    (tmp_path / "laps" / "index.sqlite3").write_bytes(b"not a database" * 100)

    reopened = LapLibrary(tmp_path / "laps")

    assert reopened.problems.damaged_index.read_bytes().startswith(b"not a database")
    assert len(reopened.problems.files_without_row) == 1
    assert reopened.add(_lap(), MONZA, "s1").time_ms == 90_000


def test_should_read_while_another_thread_adds(library: LapLibrary) -> None:
    laps = [_lap(90_000 - i, 10 * i) for i in range(20)]
    errors: list[Exception] = []

    def add_all() -> None:
        try:
            for lap in laps:
                library.add(lap, MONZA, "s1")
        except Exception as error:
            errors.append(error)

    writers = [threading.Thread(target=add_all) for _ in range(2)]
    for writer in writers:
        writer.start()
    while any(writer.is_alive() for writer in writers):
        found = library.load_best(MONZA, CAR)
        assert found is None or len(found[1].points) == 3
    assert errors == []
    assert (library.totals().lap_count, library.best(MONZA, CAR).time_ms) == (20, 89_981)


@pytest.mark.parametrize(("platform", "env", "expected_output"), [
    ("darwin", {}, "/home/me/Library/Application Support/GT7 SpeedBoard/laps"),
    ("win32", {"APPDATA": "/roaming"}, "/roaming/GT7 SpeedBoard/laps"),
    ("linux", {"XDG_DATA_HOME": "/data"}, "/data/GT7 SpeedBoard/laps"),
    ("linux", {}, "/home/me/.local/share/GT7 SpeedBoard/laps"),
])
def test_should_choose_default_directory_per_platform(
    platform: str, env: dict[str, str], expected_output: str
) -> None:
    assert default_directory(platform, env, Path("/home/me")) == Path(expected_output)


@pytest.mark.parametrize("extras", [EXTRAS, LapExtras()], ids=["all known", "all unknown"])
def test_should_return_extras_as_given(library: LapLibrary, extras: LapExtras) -> None:
    library.add(_lap(), MONZA, "s1", extras=extras)

    assert _extras_of(library.best(MONZA, CAR)) == extras


def test_should_change_tyre_label_of_given_laps_only(library: LapLibrary) -> None:
    first, second, other = (library.add(_lap(start=100 * i), MONZA, "s1", extras=EXTRAS).id for i in range(3))

    library.set_tyre_label([first, second], " RH ")
    library.set_tyre_label([second], " ")

    assert {r.id: r.tyre_label for r in library.laps()} == {first: "RH", second: None, other: "RM"}


def test_should_label_no_lap_when_one_does_not_exist(library: LapLibrary) -> None:
    lap_id = library.add(_lap(), MONZA, "s1").id

    with pytest.raises(LapNotFoundError):
        library.set_tyre_label([lap_id, 999], "RH")

    assert library.best(MONZA, CAR).tyre_label is None


def _index_version(directory: Path) -> int:
    with sqlite3.connect(directory / "index.sqlite3") as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def _library_before_extras(directory: Path) -> None:
    """The first release created the table without setting a version."""
    LapLibrary(directory).add(_lap(), MONZA, "s1")
    with sqlite3.connect(directory / "index.sqlite3") as db:
        for field in dataclasses.fields(LapExtras):
            db.execute(f"ALTER TABLE laps DROP COLUMN {field.name}")
        db.execute("PRAGMA user_version = 0")


def test_should_keep_laps_when_upgrading_unversioned_index(tmp_path: Path) -> None:
    _library_before_extras(tmp_path)

    upgraded = LapLibrary(tmp_path)

    old, _ = upgraded.load_best(MONZA, CAR)
    assert (old.time_ms, _extras_of(old)) == (90_000, LapExtras())
    assert _extras_of(upgraded.add(_lap(start=200), MONZA, "s2", extras=EXTRAS)) == EXTRAS


def test_should_leave_index_unchanged_when_upgrade_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _library_before_extras(tmp_path)

    with monkeypatch.context() as patch:
        patch.setattr(lap_library, "MIGRATIONS", (*lap_library.MIGRATIONS, ("ALTER TABLE missing ADD COLUMN x",)))
        with pytest.raises(sqlite3.OperationalError):
            LapLibrary(tmp_path)

    assert _index_version(tmp_path) == 0
    assert LapLibrary(tmp_path).best(MONZA, CAR).time_ms == 90_000


def test_should_work_with_index_of_newer_app(library: LapLibrary, tmp_path: Path) -> None:
    library.add(_lap(start=100), MONZA, "s1")
    newer = len(lap_library.MIGRATIONS) + 1
    with sqlite3.connect(tmp_path / "laps" / "index.sqlite3") as db:
        db.execute("ALTER TABLE laps ADD COLUMN weather TEXT")
        db.execute(f"PRAGMA user_version = {newer}")

    older_app = LapLibrary(tmp_path / "laps")
    older_app.add(_lap(start=200), MONZA, "s1")

    assert (len(older_app.laps()), _index_version(tmp_path / "laps")) == (2, newer)
