"""The window of the app: moves telemetry into the pitwall, and shows Home, Drive or Review."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QCloseEvent, QKeyEvent, QKeySequence, QResizeEvent
from PyQt6.QtWidgets import QLabel, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from sb.helpers import idToCar
from sb.lap_library import LapLibrary, LapLibraryError, SessionSummary, default_directory
from sb.race.state import DrivingState, RaceState
from sb.race.track_follower import TrackSource
from sb.trackdetector import TrackDetector
from sb.ui.background import Background
from sb.ui.drive import DriveScreen
from sb.ui.drive_view import SIGNAL_TIMEOUT_S
from sb.ui.engineer import Voice
from sb.ui.home import HomeScreen
from sb.ui.lap_keeper import SessionLap
from sb.ui.navigation import KeyLine, NavigationBar, full_screen_key
from sb.ui.pitwall import LibraryOverview, Pitwall, PitwallOptions
from sb.ui.report import HomeView, LapEntry, count_text, date_text
from sb.ui.review import ReviewScreen
from sb.ui.saved_session import SavedLap, SavedSession
from sb.ui.settings import AppSettings, SettingsDialog
from sb.ui.sources import LiveSource, PacketSource
from sb.ui.theme import Colour

PACKET_INTERVAL_MS = 8
REPAINT_INTERVAL_MS = 34  # at most 30 times a second
TITLE = "SpeedBoard for GT7"
RECORDING_STYLE = f"background: {Colour.TRACK}; color: {Colour.TEXT}; font: bold 14px; padding: 3px 10px;"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Folders:
    laps: Path
    recordings: Path

    @classmethod
    def below(cls, directory: Path | None) -> Folders:
        laps = default_directory() if directory is None else directory / "laps"
        return cls(laps, laps.parent / "recordings")


class MainWindow(QMainWindow):
    def __init__(
        self, settings: AppSettings, folders: Folders, replay: PacketSource | None = None,
        detector: TrackSource | None = None, voice: Voice | None = None,
    ) -> None:
        super().__init__()
        self._settings = settings
        self._folders = folders
        self._background = Background()
        self._library, self._library_problem = _open_library(folders.laps)
        self._detector = detector or TrackDetector()
        is_saving = settings.saves_laps and (replay is None or replay.is_live)
        self.pitwall = Pitwall(self._library, self._background, self._detector,
                               PitwallOptions(is_saving, settings.has_instructions, settings.has_engineer), voice)
        self._source = replay or self._connect()
        self._overview = LibraryOverview()
        self._home_view: HomeView | None = None
        self._can_open_drive = True
        self._was_on_track = False
        self._lap_count = 0
        self._shows_saved = False  # in Review, instead of the current session

        self._build_screens()
        self._keys = self._build_keys()
        self._packet_timer = self._start_timer(PACKET_INTERVAL_MS, self.take_packets)
        self._repaint_timer = self._start_timer(REPAINT_INTERVAL_MS, self.refresh)
        self.show_home()

    def _build_screens(self) -> None:
        self.setWindowTitle(TITLE)
        self.resize(1280, 800)
        self.home, self.drive, self.review = HomeScreen(), DriveScreen(), ReviewScreen()
        self.home.settings_requested.connect(self.open_settings)
        self.home.session_requested.connect(self.open_session)
        self.review.reject_requested.connect(self._toggle_rejected)
        self._screens = QStackedWidget()
        for screen in (self.home, self.drive, self.review):
            self._screens.addWidget(screen)
        self.navigation = NavigationBar(("Home", "Drive", "Review"))
        self.navigation.selected.connect(self._show_page)
        content = QWidget()
        content.setStyleSheet(f"background: {Colour.BACKGROUND};")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.navigation)
        layout.addWidget(self._screens, 1)
        self.key_line = KeyLine()
        layout.addWidget(self.key_line)
        self.setCentralWidget(content)

        self._recording_label = QLabel("●  RECORDING", self)
        self._recording_label.setStyleSheet(RECORDING_STYLE)
        self._recording_label.adjustSize()
        self._recording_label.hide()

    def _build_keys(self) -> dict[Qt.Key, Callable[[], None]]:
        """Up, Down and Enter belong to Home and
        Review, C, X, F and P to Review."""
        return {
            Qt.Key.Key_1: self.show_home,
            Qt.Key.Key_2: self.show_drive,
            Qt.Key.Key_3: self.show_review,
            Qt.Key.Key_Left: lambda: self._show_page(self._screens.currentIndex() - 1),
            Qt.Key.Key_Right: lambda: self._show_page(self._screens.currentIndex() + 1),
            Qt.Key.Key_Space: self._toggle_review,
            Qt.Key.Key_H: self.show_home,
            Qt.Key.Key_Escape: self.show_home,
            Qt.Key.Key_R: self._toggle_recording,
            Qt.Key.Key_I: self._toggle_instructions,
            Qt.Key.Key_M: self._toggle_engineer,
            Qt.Key.Key_S: self._toggle_saved,
            Qt.Key.Key_U: self._unload_session,
            Qt.Key.Key_Comma: self.open_settings,
        }

    def _start_timer(self, interval_ms: int, action: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.timeout.connect(action)
        timer.start(interval_ms)
        return timer

    # Telemetry

    def take_packets(self) -> None:
        if self._source is not None:
            for plain, raw in self._source.take():
                self.pitwall.process(plain, raw)
        self._background.deliver()

    def refresh(self) -> None:
        state = self.pitwall.state()
        self._open_drive_on_track(state.driving)
        self._show_navigation(state)
        engineer = self.pitwall.engineer
        if state.driving is not DrivingState.ON_TRACK and self._was_on_track:
            engineer.be_quiet()
        self._was_on_track = state.driving is DrivingState.ON_TRACK

        screen = self._screens.currentWidget()
        self._notice_new_lap()
        if screen is self.drive:
            self.drive.show_view(self.pitwall.drive.view(state))
            self.drive.show_engineer(engineer.said, engineer.is_on)
        elif screen is self.home:
            self._refresh_home(state)

    def _notice_new_lap(self) -> None:
        """Review then goes back to the current session"""
        lap_count = len(self.pitwall.keeper.laps)
        if lap_count == self._lap_count:
            return
        self._lap_count, self._shows_saved = lap_count, False
        if self._screens.currentWidget() is self.review:
            self._refresh_review()

    def _open_drive_on_track(self, driving: DrivingState) -> None:
        """Once per drive, so that Home stays when the driver goes back to it on the track"""
        if driving in (DrivingState.NO_DATA, DrivingState.IN_MENU):
            self._can_open_drive = True
        elif driving is DrivingState.ON_TRACK and self._can_open_drive:
            self._can_open_drive = False
            if self._screens.currentWidget() is self.home:
                self.show_drive()

    def _connect(self) -> PacketSource | None:
        return LiveSource(self._settings.ip) if self._settings.ip else None

    # Screens

    def show_home(self) -> None:
        self._switch_to(self.home)
        self.pitwall.load_overview(self._use_overview)
        self._refresh_home(self.pitwall.state())

    def show_drive(self) -> None:
        self.drive.show_view(self.pitwall.drive.view(self.pitwall.state()))
        self._switch_to(self.drive)

    def show_review(self) -> None:
        self._refresh_review()
        self._switch_to(self.review)

    def _show_page(self, index: int) -> None:
        pages = (self.show_home, self.show_drive, self.show_review)
        if 0 <= index < len(pages):
            pages[index]()

    def _keys_of(self, screen: QWidget) -> tuple[str, ...]:
        """Review shows its own, because they change with what is on it"""
        if screen is self.review:
            return ()
        full_screen = f"{full_screen_key()} full screen"
        if screen is self.home:
            sessions = ("↑ ↓ Enter open session",) if self._overview.sessions else ()
            unload = ("U unload",) if self.pitwall.saved.session else ()
            return "Space Drive", *sessions, *unload, "Comma settings", "R record", full_screen
        instructions = f"I instructions {'on' if self._settings.has_instructions else 'off'}"
        voice = (f"M engineer {'on' if self.pitwall.engineer.is_on else 'off'}",) if self.pitwall.engineer.is_available else ()
        return "Space Review", "H Home", instructions, *voice, "R record", full_screen

    def _show_navigation(self, state: RaceState) -> None:
        """Out of the way while driving, back as soon as the game is paused"""
        is_driving = state.driving is DrivingState.ON_TRACK and self._screens.currentWidget() is self.drive
        self.navigation.setVisible(not is_driving)

    def _switch_to(self, screen: QWidget) -> None:
        self._screens.setCurrentWidget(screen)
        self.navigation.show_selected(self._screens.currentIndex())
        self.key_line.show_keys(*self._keys_of(screen))
        self._show_navigation(self.pitwall.state())
        screen.setFocus()

    def _toggle_review(self) -> None:
        if self._screens.currentWidget() is self.drive:
            self.show_review()
        else:
            self.show_drive()

    def _use_overview(self, overview: LibraryOverview) -> None:
        self._overview = overview
        self._home_view = None
        self._refresh_keys()

    def _refresh_home(self, state: RaceState) -> None:
        view = self._make_home_view(state)
        if view != self._home_view:
            self._home_view = view
            self.home.show_home(view)

    def _make_home_view(self, state: RaceState) -> HomeView:
        is_connected = state.connection_age_s is not None and state.connection_age_s <= SIGNAL_TIMEOUT_S
        connection, detail = self._describe_connection(state, is_connected)
        overview = self._overview
        return HomeView(
            connection, self._library_problem or detail, is_connected,
            overview.best_laps, overview.sessions, overview.size_bytes, overview.lap_count,
            *_describe_loading(self.pitwall.saved.session))

    def _describe_connection(self, state: RaceState, is_connected: bool) -> tuple[str, str]:
        if self._source is None:
            return "PlayStation address missing", "Press the comma key and enter the address of your PS5."
        if not self._source.is_live:
            return f"Replay of {self._source.name}", "Laps of a replay are not saved."
        if not is_connected:
            return "Looking for the PlayStation", (
                f"No answer from {self._source.name}. Start GT7, or change the address in the settings.")
        if state.driving is DrivingState.IN_MENU:
            return "PlayStation connected", "Waiting for you to go on track. Drive opens by itself."
        return "PlayStation connected", "You are on track. Press Space for Drive."

    def _refresh_review(self) -> None:
        saved = self.pitwall.saved.session
        if self._shows_saved and saved is not None:
            summary = saved.summary
            self.review.show_saved(_entries(saved.laps), summary.track, idToCar(summary.car_id),
                                   date_text(summary.last_driven_at))
            return
        state = self.pitwall.state()
        self.review.show_laps(
            _entries(self.pitwall.keeper.laps), self.pitwall.session.stints, state.track, idToCar(state.car_id), state.target_lap)
        self.review.use_saved_laps(self.pitwall.saved_laps(), saved is not None and saved.is_ready)

    def _toggle_rejected(self, key: object) -> None:
        if isinstance(key, SavedLap):
            self.pitwall.toggle_saved_rejected(key)
        else:
            self.pitwall.toggle_rejected(key)
        self._refresh_review()

    # Sessions from the library

    def open_session(self, summary: SessionSummary) -> None:
        """Loads it if needed, and shows it once it is ready, unless the driver went elsewhere"""
        loaded = self.pitwall.saved.session
        if summary.session_id == self.pitwall.keeper.session_id:
            self._shows_saved = False
            self.show_review()
        elif loaded is None or loaded.summary.key != summary.key:
            self._shows_saved = False
            self.pitwall.load_session(summary, self._show_loaded)
            self._refresh_keys()
        elif loaded.is_ready:
            self._show_loaded()

    def _show_loaded(self) -> None:
        if self._screens.currentWidget() is self.home:
            self._shows_saved = True
            self.show_review()

    def _toggle_saved(self) -> None:
        saved = self.pitwall.saved.session
        if self._screens.currentWidget() is self.review and saved is not None and saved.is_ready:
            self._shows_saved = not self._shows_saved
            self._refresh_review()

    def _unload_session(self) -> None:
        if self._screens.currentWidget() is self.home:
            self._shows_saved = False
            self.pitwall.unload_session()
            self._refresh_keys()

    # Keys

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.FullScreen):
            self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)
        elif event.key() in self._keys and not self._has_modifier(event) and not event.isAutoRepeat():
            self._keys[event.key()]()
        else:
            super().keyPressEvent(event)

    @staticmethod
    def _has_modifier(event: QKeyEvent) -> bool:
        """Arrow keys always come with the keypad modifier on a Mac"""
        return bool(event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)

    def open_settings(self) -> None:
        dialog = SettingsDialog(self._settings, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(self._apply_settings)
        dialog.open()

    def _apply_settings(self) -> None:
        self._apply_instructions()
        if self.pitwall.engineer.is_on != self._settings.has_engineer:
            self._apply_engineer()
        if self._source is not None and not self._source.is_live:
            return
        self.pitwall.keeper.is_saving = self._settings.saves_laps
        if self._source is None or self._source.name != self._settings.ip:
            self._stop_source()
            self._source = self._connect()

    def _toggle_instructions(self) -> None:
        self._settings.has_instructions = not self._settings.has_instructions
        self._apply_instructions()

    def _apply_instructions(self) -> None:
        self.pitwall.drive.set_instructions(self._settings.has_instructions)
        self._refresh_keys()

    def _toggle_engineer(self) -> None:
        self._settings.has_engineer = not self._settings.has_engineer
        self._apply_engineer()

    def _apply_engineer(self) -> None:
        self.pitwall.engineer.switch(self._settings.has_engineer)
        self._refresh_keys()

    def _refresh_keys(self) -> None:
        self.key_line.show_keys(*self._keys_of(self._screens.currentWidget()))

    def _toggle_recording(self) -> None:
        if self._source is None or not self._source.is_live:
            return
        if self._source.is_recording:
            self._source.stop_recording()
        else:
            self._source.start_recording(self._folders.recordings)
        self._show_recording()

    def _show_recording(self) -> None:
        self._recording_label.setVisible(self._source is not None and self._source.is_recording)
        self._recording_label.move((self.width() - self._recording_label.width()) // 2, 6)
        self._recording_label.raise_()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._show_recording()

    # Closing

    def _stop_source(self) -> None:
        if self._source is not None:
            self._source.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Hides at once, because the receiver can take two seconds, and a lap may still be being saved"""
        self.hide()
        self._packet_timer.stop()
        self._repaint_timer.stop()
        self.pitwall.engineer.be_quiet()
        self._stop_source()
        self._detector.stopDetection()
        self._background.close()
        super().closeEvent(event)


def _entries(laps: Sequence[SessionLap | SavedLap]) -> list[LapEntry]:
    return [LapEntry(entry, entry.lap.points[0].current_lap, entry.lap, entry.is_rejected) for entry in laps]


def _describe_loading(saved: SavedSession | None) -> tuple[tuple[str, str, int] | None, str]:
    if saved is None:
        return None, ""
    waiting = f"Loading, {count_text(saved.waiting_count, 'lap')} left" if saved.waiting_count else "Loading"
    return saved.summary.key, "" if saved.is_ready else waiting


def _open_library(directory: Path) -> tuple[LapLibrary | None, str]:
    try:
        return LapLibrary(directory), ""
    except (LapLibraryError, OSError, sqlite3.Error) as error:
        logger.exception("No lap library")
        return None, f"Laps cannot be saved: {error}"
