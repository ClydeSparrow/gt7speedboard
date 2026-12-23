"""Home screen: connection, best laps and recent sessions."""

from __future__ import annotations

from dataclasses import dataclass, replace

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QKeyEvent, QMouseEvent, QPaintEvent
from PyQt6.QtWidgets import QWidget

from sb.lap_library import SessionSummary
from sb.ui.report import HomeCard, HomeView, build_best_lap_cards, build_session_cards, library_text, loaded_text
from sb.ui.theme import DESIGN_HEIGHT, DESIGN_WIDTH, Colour, ScreenPainter

ALIGN_RIGHT, ALIGN_CENTRE = Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter
MEDIUM = QFont.Weight.Medium

CONNECTION_AREA = QRectF(40, 40, DESIGN_WIDTH - 80, 170)
SETTINGS_AREA = QRectF(1240, 60, 212, 130)
CARDS_TOP, CARDS_BOTTOM = 296, 890


@dataclass(frozen=True)
class CardSize:
    height: int
    pitch: int

    @property
    def fitting(self) -> int:
        return (CARDS_BOTTOM - CARDS_TOP + self.pitch - self.height) // self.pitch


LARGE_CARDS, SMALL_CARDS = CardSize(120, 136), CardSize(88, 100)
SELECTION_KEYS = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}


@dataclass(frozen=True)
class Column:
    title: str
    empty_title: str
    empty_detail: str
    x: int
    width: int
    padding: int
    title_size: int
    value_width: int = 0


BEST_LAPS = Column("BEST LAPS", "No laps saved yet", "Every valid lap you finish is saved. Your best on each track "
                   "shows up here.", 40, 930, 30, 34, 240)
SESSIONS = Column("RECENT SESSIONS", "No sessions yet", "Go on track, and they are listed here.", 1000, 472, 26, 30)


class SessionList:
    """The sessions, newest first, and the part of them that fits on the screen"""

    def __init__(self) -> None:
        self.sessions: list[SessionSummary] = []
        self.selected = 0
        self.first = 0

    @property
    def size(self) -> CardSize:
        return LARGE_CARDS if len(self.sessions) <= LARGE_CARDS.fitting else SMALL_CARDS

    def update(self, sessions: list[SessionSummary]) -> None:
        """Keeps the selection, unless the newest one was selected and there is a newer one now"""
        old_key = self.sessions[self.selected].key if self.sessions and self.selected else None
        self.sessions = sorted(sessions, key=lambda session: session.last_driven_at, reverse=True)
        self.selected = next((i for i, session in enumerate(self.sessions) if session.key == old_key), 0)
        self.move(0)

    def move(self, step: int) -> None:
        self.selected = min(max(self.selected + step, 0), max(len(self.sessions) - 1, 0))
        self.first = min(max(self.first, self.selected - self.size.fitting + 1), self.selected)

    def index_at(self, position: QPointF) -> int | None:
        row = int((position.y() - CARDS_TOP) // self.size.pitch)
        index = self.first + row
        is_on_card = (SESSIONS.x <= position.x() <= SESSIONS.x + SESSIONS.width and 0 <= row < self.size.fitting
                      and (position.y() - CARDS_TOP) % self.size.pitch <= self.size.height)
        return index if is_on_card and index < len(self.sessions) else None


class HomeScreen(QWidget):
    settings_requested = pyqtSignal()
    session_requested = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._view = HomeView("", "", False, [], [], 0)
        self._best_laps: list[HomeCard] = []
        self._session_list = SessionList()

    def show_home(self, view: HomeView) -> None:
        self._view = view
        self._best_laps = build_best_lap_cards(view.best_laps)
        self._session_list.update(view.sessions)
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Comma:
            self.settings_requested.emit()
        elif event.key() in SELECTION_KEYS:
            self._session_list.move(SELECTION_KEYS[event.key()])
            self.update()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._session_list.sessions:
            self._request_selected()
        else:
            event.ignore()

    def _request_selected(self) -> None:
        self.session_requested.emit(self._session_list.sessions[self._session_list.selected])

    def mousePressEvent(self, event: QMouseEvent) -> None:
        factor = min(self.width() / DESIGN_WIDTH, self.height() / DESIGN_HEIGHT)
        centre = QPointF(self.width() / 2, self.height() / 2)
        position = (event.position() - centre) / factor + QPointF(DESIGN_WIDTH / 2, DESIGN_HEIGHT / 2)
        index = self._session_list.index_at(position)
        if SETTINGS_AREA.contains(position):
            self.settings_requested.emit()
        elif index is not None:
            self._session_list.selected = index
            self.update()
            self._request_selected()
        else:
            event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:
        with ScreenPainter(self) as painter:
            painter.scale_to(self.width(), self.height())
            _paint_connection(painter, self._view)
            _paint_column(painter, BEST_LAPS, self._best_laps)
            self._paint_sessions(painter)
            if self._view.library_size_bytes > 0:
                painter.text(QRectF(40, 900, DESIGN_WIDTH - 80, 34), f"{library_text(self._view)} saved", 20,
                             Colour.DIM, ALIGN_CENTRE, MEDIUM)


    def _paint_sessions(self, painter: ScreenPainter) -> None:
        sessions = self._session_list
        cards = build_session_cards(sessions.sessions)
        for index, session in enumerate(sessions.sessions):
            if session.key == self._view.loaded_key:
                cards[index] = replace(cards[index], detail=self._view.loading or loaded_text(session), is_marked=True)
        _paint_column(painter, SESSIONS, cards, sessions.first, sessions.selected if cards else None)


def _paint_connection(painter: ScreenPainter, view: HomeView) -> None:
    painter.box(CONNECTION_AREA, Colour.CARD)
    painter.box(QRectF(76, 107, 36, 36), Colour.FASTER if view.is_connected else Colour.SLOWER, 18)
    painter.text(QRectF(140, 62, 1080, 70), view.connection, 54)
    painter.text(QRectF(140, 128, 1080, 50), view.detail, 28, Colour.DIM, weight=MEDIUM)
    painter.text(SETTINGS_AREA.adjusted(0, 0, -20, 0), "Settings  ,", 26, Colour.DIM, ALIGN_RIGHT, MEDIUM)


def _paint_column(
    painter: ScreenPainter, column: Column, cards: list[HomeCard], first: int = 0, selected: int | None = None
) -> None:
    painter.text(QRectF(column.x, 240, column.width / 2, 50), column.title, 24, Colour.DIM)
    size = LARGE_CARDS if len(cards) <= LARGE_CARDS.fitting else SMALL_CARDS
    shown = cards[first:first + size.fitting]
    if len(shown) < len(cards):
        part = f"{first + 1} to {first + len(shown)}" if first else f"newest {len(shown)}"
        painter.text(QRectF(column.x + column.width / 2, 240, column.width / 2, 50),
                     f"{part} of {len(cards)}", 20, Colour.DIM, ALIGN_RIGHT, MEDIUM)
    for index, card in enumerate(shown or [HomeCard(column.empty_title, column.empty_detail)]):
        area = QRectF(column.x, CARDS_TOP + index * size.pitch, column.width, size.height)
        _paint_card(painter, area, card, column, first + index == selected)


def _paint_card(
    painter: ScreenPainter, area: QRectF, card: HomeCard, column: Column, is_selected: bool
) -> None:
    painter.box(area, Colour.SELECTED if is_selected else Colour.CARD)
    left = area.left() + column.padding
    value_width = column.value_width if card.value else 0
    width = area.width() - 2 * column.padding - value_width
    scale = area.height() / LARGE_CARDS.height
    painter.text(QRectF(left, area.top() + 12 * scale, width, 56 * scale), card.title,
                 int(column.title_size * min(1, scale * 1.15)))
    painter.text(QRectF(left, area.top() + 62 * scale, width, 44 * scale), card.detail, 24 if scale == 1 else 20,
                 Colour.TEXT if is_selected else Colour.FASTER if card.is_marked else Colour.DIM, weight=MEDIUM)
    if value_width:
        painter.text(QRectF(area.right() - column.padding - value_width, area.top(), value_width, area.height()),
                     card.value, 50 if scale == 1 else 42, Colour.FASTER, ALIGN_RIGHT)
