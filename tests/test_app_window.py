import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QSettings, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

from sb.ui.app import Folders, MainWindow
from sb.ui.pitwall import MIN_AWAY_PACKETS
from sb.ui.settings import AppSettings, SettingsDialog, open_settings
from sb.ui.sources import ReplaySource
from test_race_session import Driver, FakeDetector

FIXTURES = Path(__file__).parent / "fixtures"
Key = Qt.Key


@pytest.fixture(scope="module")
def application() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture
def source() -> SimpleNamespace:
    return SimpleNamespace(name="", is_live=True, is_recording=False, take=lambda: (), close=lambda: None)


@pytest.fixture
def window(application: QApplication, source: SimpleNamespace, tmp_path: Path):
    detector = FakeDetector()
    detector.stopDetection = lambda: None
    window = MainWindow(open_settings(tmp_path), Folders.below(tmp_path), source, detector)
    yield window
    window.close()


def press(window: MainWindow, *keys: Key) -> None:
    for key in keys:
        is_arrow = key in (Key.Key_Left, Key.Key_Right)
        modifier = Qt.KeyboardModifier.KeypadModifier if is_arrow else Qt.KeyboardModifier.NoModifier  # as on a Mac
        event = QKeyEvent(QEvent.Type.KeyPress, key, modifier)
        QApplication.sendEvent(window._screens.currentWidget(), event)


def current_screen(window: MainWindow) -> str:
    return next(name for name in ("home", "drive", "review") if getattr(window, name) is window._screens.currentWidget())


@pytest.mark.parametrize(("keys", "expected_output"), [
    pytest.param([], "home", id="start"),
    pytest.param([Key.Key_Space], "drive", id="space"),
    pytest.param([Key.Key_Space, Key.Key_Space], "review", id="space twice"),
    pytest.param([Key.Key_Space] * 3, "drive", id="back from review"),
    pytest.param([Key.Key_Space, Key.Key_H], "home", id="home key"),
    pytest.param([Key.Key_Space, Key.Key_Space, Key.Key_Escape], "home", id="escape"),
    pytest.param([Key.Key_3], "review", id="number"),
    pytest.param([Key.Key_Right, Key.Key_Right, Key.Key_Right], "review", id="right stops at the last"),
    pytest.param([Key.Key_3, Key.Key_Left], "drive", id="left"),
])
def test_should_switch_screens_with_keys(window: MainWindow, keys: list[Key], expected_output: str) -> None:
    press(window, *keys)

    assert current_screen(window) == expected_output


def test_should_switch_screens_with_a_click(window: MainWindow) -> None:
    window.navigation.buttons[2].click()

    assert current_screen(window) == "review"
    assert [button.isChecked() for button in window.navigation.buttons] == [False, False, True]


def test_should_hide_the_navigation_only_while_driving(window: MainWindow) -> None:
    driver = Driver(window.pitwall)
    window.show_drive()
    is_shown = []
    for fields in ({}, {"is_paused": True}, {}):
        driver.drive(1, range(MIN_AWAY_PACKETS), **fields)
        window.refresh()
        is_shown.append(not window.navigation.isHidden())

    assert is_shown == [False, True, False]


def test_should_open_drive_once_per_drive(window: MainWindow) -> None:
    driver = Driver(window.pitwall)
    screens = []
    for fields in ({"is_paused": True}, {}, {"is_paused": True}, {}, {"in_race": False}, {}):
        driver.drive(1, range(MIN_AWAY_PACKETS), **fields)
        window.refresh()
        screens.append(current_screen(window))
        window.show_home()

    assert screens == ["home", "drive", "home", "home", "home", "drive"]


def test_should_ignore_a_single_packet_away_from_the_track(window: MainWindow) -> None:
    driver = Driver(window.pitwall)
    driver.drive(1, range(2))
    window.refresh()
    window.show_home()
    driver.drive(1, range(2, 3), in_race=False)
    window.refresh()

    driver.drive(1, range(3, 5))
    window.refresh()

    assert current_screen(window) == "home"


@pytest.mark.parametrize("is_live", [True, False])
def test_should_not_save_laps_of_a_replay(
    application: QApplication, source: SimpleNamespace, tmp_path: Path, is_live: bool,
) -> None:
    source.is_live = is_live
    window = MainWindow(open_settings(tmp_path), Folders.below(tmp_path), source, SimpleNamespace(stopDetection=int))

    assert window.pitwall.keeper.is_saving is is_live
    window.close()


def test_should_take_the_address_from_the_old_app_once(tmp_path: Path) -> None:
    old = QSettings(str(tmp_path / "old.ini"), QSettings.Format.IniFormat)
    old.setValue("ip", "192.168.1.20")
    store = QSettings(str(tmp_path / "new.ini"), QSettings.Format.IniFormat)

    first = AppSettings(store, old).ip
    AppSettings(store, old).ip = "192.168.1.30"

    assert (first, AppSettings(store, old).ip, old.value("ip")) == ("192.168.1.20", "192.168.1.30", "192.168.1.20")


@pytest.mark.parametrize(("typed", "expected_output"), [
    pytest.param(" 192.168.1.20 ", "192.168.1.20", id="address"),
    pytest.param("my-ps5", "", id="name"),
])
def test_should_accept_only_addresses(
    application: QApplication, tmp_path: Path, typed: str, expected_output: str,
) -> None:
    settings = open_settings(tmp_path)
    dialog = SettingsDialog(settings)
    dialog.ip.setText(typed)

    dialog.accept()

    assert settings.ip == expected_output


def test_should_replay_at_the_chosen_speed() -> None:
    times = iter([0.0, 0.05, 0.1, 5.0])
    replay = ReplaySource(FIXTURES / "pit_stop.gt7laps", speed=2, clock=lambda: next(times))

    assert [len(list(replay.take())) for _ in range(4)] == [0, 5, 6, 12]


def test_should_show_the_keys_of_each_screen(window: MainWindow) -> None:
    shown = {}
    for name, key in (("home", Key.Key_1), ("drive", Key.Key_2), ("review", Key.Key_3)):
        press(window, key)
        shown[name] = not window.key_line.isHidden() and window.key_line.text().split("  ")[0]

    assert shown == {"home": "Space Drive", "drive": "Space Review", "review": False}


def test_should_remember_that_the_engineer_is_turned_off(
    application: QApplication, source: SimpleNamespace, tmp_path: Path,
) -> None:
    detector = FakeDetector()
    detector.stopDetection = lambda: None
    voice = SimpleNamespace(is_speaking=False, speak=lambda text: None, stop=lambda: None)
    window = MainWindow(open_settings(tmp_path), Folders.below(tmp_path), source, detector, voice)

    press(window, Key.Key_2, Key.Key_M)
    window._settings._store.sync()

    assert "M engineer off" in window.key_line.text()
    assert not window.pitwall.engineer.is_on
    assert not open_settings(tmp_path).has_engineer
    window.close()


def test_should_remember_that_instructions_are_turned_off(window: MainWindow, tmp_path: Path) -> None:
    press(window, Key.Key_2, Key.Key_I)
    window._settings._store.sync()

    assert "I instructions off" in window.key_line.text()
    assert not window.pitwall.drive.has_instructions
    assert not open_settings(tmp_path).has_instructions
