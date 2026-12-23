from datetime import UTC, datetime
from pathlib import Path

import pytest

from sb.lap_library import LapExtras, LapLibrary, LapQuery, SessionSummary
from sb.ui.background import Background
from sb.ui.home import SessionList
from sb.ui.pitwall import Lesson, Pitwall
from sb.ui.saved_session import SessionLoader
from test_app_window import Key, application, current_screen, press, source, window  # noqa: F401
from test_lap_comparator import CRUISE_KMH, FIRST_CORNER, SECOND_CORNER, TWO_CORNERS, _between, _drive
from test_lap_library import CAR, MONZA, _lap
from test_pitwall import DirectWork
from test_race_session import FakeDetector


def summary_of(library: LapLibrary, session_id: str) -> SessionSummary:
    return next(s for s in library.recent_sessions() if s.session_id == session_id)


@pytest.fixture
def library(tmp_path: Path) -> LapLibrary:
    library = LapLibrary(tmp_path / "laps")
    for number in (1, 2, 3):
        library.add(_lap(90_000 + number, start=100 * number, number=number), MONZA, "earlier")
    library.add(_lap(80_000, start=900), MONZA, "another")
    return library


@pytest.mark.parametrize(("track", "car_id", "expected_output"), [
    pytest.param(MONZA, CAR, [90_001, 90_003], id="same track and car"),
    pytest.param(MONZA, CAR + 1, [], id="another car"),
    pytest.param("Monza - Short", CAR, [], id="another track"),
    pytest.param(None, CAR, [], id="track not known yet"),
])
def test_should_use_saved_laps_only_where_they_compare(
    library: LapLibrary, track: str | None, car_id: int, expected_output: list[int],
) -> None:
    library.reject(library.laps(LapQuery(session_id="earlier"))[1].id)
    loader = SessionLoader(library, DirectWork())
    summary = summary_of(library, "earlier")
    loader.load(SessionSummary(summary.session_id, MONZA, summary.car_id, summary.last_driven_at, 3, None), int)

    is_same_car = car_id == CAR
    laps = loader.session.usable_laps(track, summary.car_id if is_same_car else summary.car_id + 1)

    assert [lap.time for lap in laps] == expected_output


def test_should_leave_out_a_damaged_lap(library: LapLibrary, tmp_path: Path) -> None:
    damaged = library.laps(LapQuery(session_id="earlier"))[0]
    path = tmp_path / "laps" / damaged.file_name
    path.write_bytes(bytes(damaged.size_bytes))
    loader, ready = SessionLoader(library, DirectWork()), []

    loader.load(summary_of(library, "earlier"), lambda: ready.append(True))

    assert ([saved.lap.time for saved in loader.session.laps], ready) == ([90_002, 90_003], [True])


def test_should_forget_a_session_that_is_unloaded_while_it_loads(library: LapLibrary) -> None:
    background, ready = Background(), []
    loader = SessionLoader(library, background)

    loader.load(summary_of(library, "earlier"), lambda: ready.append(True))
    loader.unload()
    deliver(background)
    background.close()

    assert (loader.session, ready) == (None, [])


def test_should_coach_with_a_loaded_session_and_count_its_best_lap_once(monkeypatch: pytest.MonkeyPatch) -> None:
    pitwall = Pitwall(None, DirectWork(), FakeDetector())
    best = _drive(TWO_CORNERS, speed=_between(*SECOND_CORNER, 150, CRUISE_KMH))
    copy_of_best = _drive(TWO_CORNERS, speed=_between(*SECOND_CORNER, 150, CRUISE_KMH))
    saved = [_drive(TWO_CORNERS, speed=_between(*FIRST_CORNER, 120, CRUISE_KMH)) for _ in range(4)]
    monkeypatch.setattr(pitwall, "saved_laps", lambda: [*saved, copy_of_best])
    pitwall.keeper.add(best, LapExtras())
    pitwall.session.set_reference_lap(best)
    tips = []
    pitwall.drive.set_tips = tips.append

    pitwall._use_lesson(Lesson(best, saved[0]))
    pitwall._update_tips()

    assert len(pitwall._usable_laps(best)) == 5
    assert [(tip.corner, tip.advice) for tip in tips[-1]] == [("T2", "CARRY SPEED")]


def open_first_session(window) -> None:
    window._library.add(_lap(90_001, number=1), MONZA, "earlier")
    window.show_home()
    deliver(window._background)
    window.refresh()
    press(window, Key.Key_Return)


def deliver(background: Background) -> None:
    """Waits for the worker, also for work that finished work asks for"""
    while background._pending:
        background._pending[0][0].result()
        background.deliver()


def test_should_open_a_session_from_home_and_switch_back(window) -> None:  # noqa: F811
    open_first_session(window)
    deliver(window._background)
    shown = [(current_screen(window), [entry.lap.time for entry in window.review._selection.entries])]
    press(window, Key.Key_S)
    shown.append((current_screen(window), window.review._selection.entries))
    press(window, Key.Key_H, Key.Key_U)

    assert shown == [("review", [90_001]), ("review", [])]
    assert window.pitwall.saved.session is None


def test_should_review_the_current_session_after_a_new_lap(window) -> None:  # noqa: F811
    open_first_session(window)
    deliver(window._background)
    press(window, Key.Key_H)
    window.pitwall.keeper.add(_lap(95_000), LapExtras())
    window.refresh()
    press(window, Key.Key_3)

    assert [entry.lap.time for entry in window.review._selection.entries] == [95_000]


def test_should_not_leave_drive_when_a_session_is_ready(window) -> None:  # noqa: F811
    open_first_session(window)
    window.show_drive()
    deliver(window._background)

    assert current_screen(window) == "drive"
    assert window.pitwall.saved.session.is_ready


def test_should_reject_a_saved_lap_in_the_library(window) -> None:  # noqa: F811
    open_first_session(window)
    deliver(window._background)
    press(window, Key.Key_X)
    deliver(window._background)

    assert window._library.laps()[0].rejected


def test_should_scroll_to_the_selected_session() -> None:
    sessions = [SessionSummary(str(day), "", 1, datetime(2026, 1, day, tzinfo=UTC), 1, None) for day in range(1, 11)]
    listed = SessionList()
    listed.update(sessions)

    listed.move(7)
    shown = listed.first, listed.selected
    listed.update([*sessions, SessionSummary("new", "", 1, datetime(2026, 2, 1, tzinfo=UTC), 1, None)])

    assert shown == (2, 7)
    assert listed.sessions[listed.selected].session_id == "3"
