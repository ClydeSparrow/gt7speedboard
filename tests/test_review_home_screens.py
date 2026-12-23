import os
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication, QWidget

from sb.lap_library import SessionSummary
from sb.laps import Lap
from sb.race.stints import LapFigures, Stint, StintLog, TyreTemperatures
from sb.ui.home import HomeScreen
from sb.ui.report import HomeView, LapEntry, build_session_cards, library_text
from sb.ui.review import ReviewScreen
from test_lap_comparator import CRUISE_KMH, FIRST_CORNER, TWO_CORNERS, _between, _drive

LAP_COUNT = 30
Key = Qt.Key


@pytest.fixture(scope="module")
def application() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture
def review(application: QApplication) -> ReviewScreen:
    screen = ReviewScreen()
    screen.resize(1920, 1080)
    show_laps(screen, LAP_COUNT)
    return screen


def show_laps(screen: ReviewScreen, lap_count: int, log: StintLog | None = None) -> None:
    point = SimpleNamespace(position_x=0, position_z=0, fuel_capacity=0, total_positions=1, total_laps=0)
    laps = [LapEntry(f"key {n}", n, Lap(90_000 + n, [point]), False) for n in range(1, lap_count + 1)]
    screen.show_laps(laps, log or StintLog(60), None, "", None)


def press(widget: QWidget, *keys: Key) -> bool:
    """Returns whether the last key was handled"""
    for key in keys:
        event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, event)
    return event.isAccepted()


def rejected_key(screen: ReviewScreen) -> object:
    """The key of the selected lap, as the app hears it"""
    heard = []
    screen.reject_requested.connect(heard.append)
    press(screen, Key.Key_X)
    return heard[0]


@pytest.mark.parametrize(("keys", "expected_output"), [
    pytest.param([Key.Key_Space], False, id="space"),
    pytest.param([Key.Key_Escape], False, id="escape"),
    pytest.param([Key.Key_C, Key.Key_Escape], True, id="escape while choosing"),
    pytest.param([Key.Key_C, Key.Key_Escape, Key.Key_Escape], False, id="escape after choosing"),
    pytest.param([Key.Key_F, Key.Key_X], False, id="reject without seeing the lap"),
])
def test_should_leave_other_keys_to_the_window(
    review: ReviewScreen, keys: list[Key], expected_output: bool
) -> None:
    assert press(review, *keys) is expected_output


def test_should_not_move_the_selection_while_choosing_the_lap_to_compare_with(review: ReviewScreen) -> None:
    press(review, Key.Key_Down, Key.Key_C, Key.Key_Up, Key.Key_Return)

    assert rejected_key(review) == "key 29"


def test_should_select_the_clicked_lap_in_a_scrolled_list(review: ReviewScreen) -> None:
    press(review, *[Key.Key_Down] * 14)  # lap 16 is in the last row now, lap 25 in the first
    scale, margin = 1080 / 945, (1920 - 1512 * 1080 / 945) / 2
    position = QPointF(margin + 100 * scale, (222 + 64 + 10) * scale)

    QApplication.sendEvent(review, QMouseEvent(
        QEvent.Type.MouseButtonPress, position, position, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))

    assert rejected_key(review) == "key 24"


@pytest.mark.parametrize("stint_count", [1, 20])
def test_should_paint_fuel_and_tyres(review: ReviewScreen, stint_count: int) -> None:
    temperatures = TyreTemperatures(0, 0, 0, 0)
    log = StintLog(60)
    log.stints = [Stint(n, n, standing_seconds=n - 1, completed_laps=1) for n in range(1, stint_count + 1)]
    log.laps = [LapFigures(n, True, 0, 0, temperatures, temperatures, 0, n - 1) for n in range(1, stint_count + 1)]
    show_laps(review, stint_count, log)
    press(review, Key.Key_F)

    assert not review.grab().isNull()


def test_should_ask_for_settings_with_the_comma_key(application: QApplication) -> None:
    screen, heard = HomeScreen(), []
    screen.settings_requested.connect(lambda: heard.append(True))

    press(screen, Key.Key_Comma)

    assert heard == [True]


def test_should_list_the_newest_session_first() -> None:
    sessions = [SessionSummary(track, track, 1, datetime(2026, 1, day, 12, tzinfo=UTC), 1, best)
                for track, day, best in (("Old", 1, 90_000), ("New", 2, None))]

    cards = build_session_cards(sessions)

    assert [(card.title, card.detail) for card in cards] == [
        ("New", "1 lap, all rejected, 2 Jan"), ("Old", "1 lap, 1:30.000 best, 1 Jan")]


@pytest.mark.parametrize(("size", "lap_count", "expected_output"), [
    (1_100_000_000, 412, "412 laps, 1.1 GB"),
    (23_540_664, None, "24 MB"),
])
def test_should_tell_the_library_size(size: int, lap_count: int | None, expected_output: str) -> None:
    assert library_text(HomeView("", "", True, [], [], size, lap_count)) == expected_output


def test_should_show_the_possible_lap_only_with_enough_laps(application: QApplication) -> None:
    laps = [LapEntry(n, n, _drive(TWO_CORNERS, speed=_between(*FIRST_CORNER, 180 - 5 * n, CRUISE_KMH)), False)
            for n in range(1, 7)]
    titles = []
    for lap_count in (4, 6):
        screen = ReviewScreen()
        screen.show_laps(laps[:lap_count], StintLog(60), None, "", None)
        press(screen, Key.Key_P)
        screen.grab()
        titles.append((screen._possible.corners.subtitle, screen._possible.model_laps))

    assert titles[0] == ("Drive 1 more valid lap to see this page", [])
    assert titles[1][1][0] == "lap 2"
