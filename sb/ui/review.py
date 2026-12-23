"""Review screen: where the time of a lap went, or fuel and tyres of the whole race."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from enum import Enum, auto

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QHideEvent, QKeyEvent, QMouseEvent, QPaintEvent, QPen, QPolygonF, QWheelEvent
from PyQt6.QtWidgets import QWidget

from sb.analysis.lap_comparator import ON_PACE_THRESHOLD_MS, AnchoredComparer, LapComparison
from sb.analysis.track_corners import corners_of_track
from sb.laps import Lap
from sb.race.stints import StintLog
from sb.ui.fuel_tyres import paint_fuel_tyres
from sb.ui.possible_lap import PossibleLapView, build_possible_lap_view
from sb.ui.report import (
    CornerLine,
    CornersView,
    FuelTyresView,
    LapEntry,
    LapRow,
    LapSelection,
    LapStatus,
    Position,
    build_corners_view,
    build_fuel_tyres_view,
    build_lap_rows,
    car_title,
    track_title,
)
from sb.ui.theme import DESIGN_HEIGHT, DESIGN_WIDTH, Colour, ScreenPainter, difference_colour

ALIGN_RIGHT, ALIGN_CENTRE = Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter
MEDIUM = QFont.Weight.Medium

LAPS_AREA = QRectF(40, 160, 270, 730)
CORNERS_AREA = QRectF(334, 160, 560, 730)
MAP_AREA = QRectF(918, 160, 554, 430)
ADVICE_AREA = QRectF(918, 614, 554, 276)

FIRST_ROW_Y, ROW_PITCH, ROW_HEIGHT, VISIBLE_ROWS = 222, 64, 58, 10
WHEEL_ANGLE_PER_ROW = 120

CORNER_ROWS = QRectF(334, 218, 560, 616)
MAX_CORNER_ROW_HEIGHT = 60
ZERO_X, MAX_BAR_WIDTH, MIN_BAR_WIDTH = 600, 170, 3
MIN_BAR_SCALE_MS = 200  # so that tiny differences do not look big

MAP_COLOUR, MAP_LABEL_COLOUR = "#5b6470", "#000000"
MAP_DRAWING_SIZE = (460, 330)
LABEL_WIDTH, LABEL_HEIGHT = 48, 34
LABEL_OFFSETS = ((0, 0), (0, -40), (0, 40), (54, 0), (-54, 0), (54, -40), (-54, 40), (0, -80), (0, 80))

CORNERS_HINT = ("↑ ↓ lap      C compare with      X reject lap      P possible lap      F fuel and tyres"
                "      Space Drive      R record")
CHOOSING_HINT = "↑ ↓ choose      Enter compare      C automatic      Esc cancel"
FUEL_HINT = ("dashed line: pit stop      fuel added and stopped: at the end of the stint"
             "      F back to laps      P possible lap      Space Drive      R record")
POSSIBLE_HINT = "P back to laps      F fuel and tyres      Space Drive      R record"
NO_FUEL_HINT = "F back to laps      P possible lap      Space Drive      R record"
NO_LAPS_HINT = "Space Drive      R record"
SWITCH_HINTS = {True: "S this session", False: "S saved session"}
SAVED_FUEL_TEXT = "Only shown for the session you are driving"


class Page(Enum):
    LAPS = auto()
    FUEL = auto()
    POSSIBLE_LAP = auto()


PAGE_KEYS = {Qt.Key.Key_F: Page.FUEL, Qt.Key.Key_P: Page.POSSIBLE_LAP}


class LapList:
    """The visible part of the lap list. Scrolls, and tells which lap is at a position."""

    def __init__(self) -> None:
        self.rows: list[LapRow] = []
        self._first_row = 0
        self._wheel_angle = 0

    def scroll_to(self, row: int) -> None:
        self._first_row = min(max(self._first_row, row - VISIBLE_ROWS + 1), row)
        self._scroll_by(0)

    def turn_wheel(self, angle: int) -> None:
        rows, self._wheel_angle = divmod(self._wheel_angle + angle, WHEEL_ANGLE_PER_ROW)
        self._scroll_by(-rows)

    def _scroll_by(self, rows: int) -> None:
        last_first_row = max(len(self.rows) - VISIBLE_ROWS, 0)
        self._first_row = min(max(self._first_row + rows, 0), last_first_row)

    def row_at(self, position: QPointF) -> int | None:
        line = int((position.y() - FIRST_ROW_Y) // ROW_PITCH)
        row = self._first_row + line
        is_on_row = LAPS_AREA.contains(position) and 0 <= line < VISIBLE_ROWS and row < len(self.rows)
        return row if is_on_row else None

    def paint(self, painter: ScreenPainter, selection: LapSelection, title: str) -> None:
        compared = selection.compared_entry()
        _paint_card(painter, LAPS_AREA, "COMPARE WITH" if selection.is_choosing else title)
        for index in range(self._first_row, min(self._first_row + VISIBLE_ROWS, len(self.rows))):
            entry = selection.entries[index]
            area = QRectF(50, FIRST_ROW_Y + (index - self._first_row) * ROW_PITCH, 244, ROW_HEIGHT)
            if entry is selection.selected:
                painter.box(area, Colour.SELECTED, 10)
            if entry is selection.candidate:
                _paint_outline(painter, area)
            marker = "vs" if entry is compared and not selection.is_choosing else ""
            _paint_lap(painter, area, self.rows[index], entry is selection.selected, marker)
        _paint_scroll_bar(painter, self._first_row, len(self.rows))


class ReviewScreen(QWidget):
    reject_requested = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._comparer = AnchoredComparer()
        self._corners_track: str | None = None  # whose corners the comparer has
        self._selection = LapSelection()
        self._lap_list = LapList()
        self._page = Page.LAPS
        self._possible: PossibleLapView | None = None  # built when it is looked at
        self._track = self._car_name = ""
        self._corners: CornersView | None = None
        self._fuel_tyres = FuelTyresView("")
        self._saved_laps: Sequence[Lap] = ()
        self._saved_date = ""
        self._switch_hint = ""

    def show_laps(
        self, laps: list[LapEntry], stint_log: StintLog, track: str | None, car_name: str, target: Lap | None
    ) -> None:
        self._selection.update(laps, target)
        if track != self._corners_track:
            self._corners_track, self._comparer = track, AnchoredComparer(corners_of_track(track))
        self._track, self._car_name = track_title(track or "Unknown track"), car_title(car_name)
        self._lap_list.rows = build_lap_rows(self._selection.entries, stint_log)
        self._fuel_tyres = build_fuel_tyres_view(self._selection.entries, stint_log)
        self._refresh()

    def show_saved(self, laps: list[LapEntry], track: str, car_name: str, date: str) -> None:
        """A session from the library. How its stops went is not saved."""
        self.show_laps(laps, StintLog(0), track, car_name, None)
        self._fuel_tyres = FuelTyresView(SAVED_FUEL_TEXT)
        self._saved_date = date
        self._set_switch(True)

    def use_saved_laps(self, laps: Sequence[Lap], has_session: bool) -> None:
        """They count for the possible lap of the current session"""
        self._saved_laps, self._saved_date = laps, ""
        self._set_switch(False if has_session else None)

    def _set_switch(self, is_saved_shown: bool | None) -> None:
        self._switch_hint = f"      {SWITCH_HINTS[is_saved_shown]}" if is_saved_shown is not None else ""
        self._refresh()

    def _refresh(self) -> None:
        selection = self._selection
        self._corners = None
        if selection.selected is not None:
            reference = selection.compared_lap()
            comparison = _compare(self._comparer, selection)
            self._corners = build_corners_view(selection, reference, comparison)
            self._lap_list.scroll_to(selection.entries.index(selection.candidate or selection.selected))
        is_possible_shown = self._corners is not None and self._page is Page.POSSIBLE_LAP
        self._possible = self._build_possible_lap() if is_possible_shown else None
        self.update()

    def _build_possible_lap(self) -> PossibleLapView:
        saved_laps = () if self._saved_date else self._saved_laps  # a saved session is looked at alone
        return build_possible_lap_view(self._selection, self._comparer, saved_laps)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        action = self._action(event.key()) if _is_plain_press(event) else None
        if action is None:
            event.ignore()
            return
        action()
        self._refresh()

    def _action(self, key: int) -> Callable[[], None] | None:
        if self._corners is None or (self._page is not Page.LAPS and key not in PAGE_KEYS):
            return None

        selection = self._selection
        moves = {Qt.Key.Key_Up: lambda: selection.move(-1), Qt.Key.Key_Down: lambda: selection.move(1)}
        if selection.is_choosing:
            actions = {
                Qt.Key.Key_Return: selection.confirm_choice,
                Qt.Key.Key_Enter: selection.confirm_choice,
                Qt.Key.Key_C: selection.compare_with_default,
                Qt.Key.Key_Escape: selection.cancel_choosing,
            }
        else:
            actions = {
                Qt.Key.Key_C: selection.start_choosing,
                Qt.Key.Key_X: lambda: self.reject_requested.emit(selection.selected.key),
                **{page_key: lambda page=page: self._toggle(page) for page_key, page in PAGE_KEYS.items()},
            }
        return (moves | actions).get(key)

    def _toggle(self, page: Page) -> None:
        self._page = Page.LAPS if self._page is page else page

    def hideEvent(self, event: QHideEvent) -> None:
        self._selection.cancel_choosing()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        row = self._lap_list.row_at(_design_position(event.position(), self))
        if self._page is not Page.LAPS or row is None:
            event.ignore()
            return
        self._selection.pick(self._selection.entries[row])
        self._refresh()

    def wheelEvent(self, event: QWheelEvent) -> None:
        self._lap_list.turn_wheel(event.angleDelta().y())
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with ScreenPainter(self) as painter:
            painter.scale_to(self.width(), self.height())
            if self._corners is None:
                _paint_empty(painter, NO_LAPS_HINT + self._switch_hint)
            elif self._possible is not None:
                self._paint_possible_lap(painter, self._possible)
            elif self._page is Page.FUEL:
                _paint_heading(painter, "Fuel and tyres", self._fuel_tyres.subtitle, self._track, self._car_name)
                if self._fuel_tyres.fuel_percent:
                    paint_fuel_tyres(painter, self._fuel_tyres)
                _paint_hint(painter, FUEL_HINT if self._fuel_tyres.fuel_percent else NO_FUEL_HINT)
            else:
                _paint_heading(painter, self._corners.title, self._corners.subtitle, self._track, self._car_name)
                self._paint_corners(painter)

    def _paint_possible_lap(self, painter: ScreenPainter, view: PossibleLapView) -> None:
        corners = view.corners
        _paint_heading(painter, corners.title, corners.subtitle, self._track, self._car_name)
        if corners.corners:
            _paint_model_laps(painter, view.model_laps)
            _paint_corner_lines(painter, corners, "WHAT YOU USUALLY LOSE")
            _paint_map(painter, corners)
            _paint_advice(painter, corners, "COSTS YOU MOST")
        _paint_hint(painter, POSSIBLE_HINT + self._switch_hint)

    def _paint_corners(self, painter: ScreenPainter) -> None:
        title = f"LAPS OF {self._saved_date.upper()}" if self._saved_date else "LAPS"
        self._lap_list.paint(painter, self._selection, title)
        _paint_corner_lines(painter, self._corners)
        _paint_map(painter, self._corners)
        _paint_advice(painter, self._corners)
        _paint_hint(painter, CHOOSING_HINT if self._selection.is_choosing else CORNERS_HINT + self._switch_hint)


def _compare(comparer: AnchoredComparer, selection: LapSelection) -> LapComparison:
    lap, other = selection.selected.lap, selection.compared_lap()
    if other is None:
        return comparer.corners_of(lap)
    return comparer.compare(lap, other, selection.anchor_lap())


def _is_plain_press(event: QKeyEvent) -> bool:
    """Without modifiers. Holding a key down only repeats moving through the laps."""
    has_modifier = bool(event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
    is_held = event.isAutoRepeat() and event.key() not in (Qt.Key.Key_Up, Qt.Key.Key_Down)
    return not has_modifier and not is_held


def _design_position(position: QPointF, widget: QWidget) -> QPointF:
    """The opposite of ScreenPainter.scale_to()"""
    width, height = widget.width(), widget.height()
    factor = min(width / DESIGN_WIDTH, height / DESIGN_HEIGHT)
    return QPointF((position.x() - (width - DESIGN_WIDTH * factor) / 2) / factor,
                   (position.y() - (height - DESIGN_HEIGHT * factor) / 2) / factor)


def _paint_empty(painter: ScreenPainter, hint: str) -> None:
    painter.text(QRectF(40, 370, DESIGN_WIDTH - 80, 80), "No laps yet", 56, align=ALIGN_CENTRE)
    painter.text(QRectF(40, 450, DESIGN_WIDTH - 80, 50), "Finish a lap, and you see here where the time went.",
                 30, Colour.DIM, ALIGN_CENTRE, MEDIUM)
    _paint_hint(painter, hint)


def _paint_heading(painter: ScreenPainter, title: str, subtitle: str, track: str, car_name: str) -> None:
    painter.text(QRectF(40, 24, 860, 70), title, 56)
    painter.text(QRectF(40, 88, 860, 44), subtitle, 30, Colour.DIM, weight=MEDIUM)
    painter.text(QRectF(918, 30, 554, 60), track, 30, align=ALIGN_RIGHT)
    painter.text(QRectF(918, 74, 554, 44), car_name, 26, Colour.DIM, ALIGN_RIGHT, MEDIUM)


def _paint_hint(painter: ScreenPainter, text: str) -> None:
    painter.text(QRectF(40, 900, DESIGN_WIDTH - 80, 34), text, 20, Colour.DIM, ALIGN_CENTRE, MEDIUM)


def _paint_card(painter: ScreenPainter, area: QRectF, title: str) -> None:
    painter.box(area, Colour.CARD)
    painter.text(QRectF(area.left() + 24, area.top() + 12, area.width() - 48, 40), title, 22, Colour.DIM)


def _paint_outline(painter: ScreenPainter, area: QRectF) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(Colour.TEXT), 3))
    painter.drawRoundedRect(area.adjusted(2, 2, -2, -2), 10, 10)


def _paint_lap(painter: ScreenPainter, area: QRectF, row: LapRow, is_selected: bool, marker: str) -> None:
    dim = Colour.TEXT if is_selected else Colour.DIM
    colour = Colour.TEXT
    if row.is_rejected or row.status is not LapStatus.TIMED:
        colour = dim
    elif row.is_fastest and not is_selected:
        colour = Colour.FASTER
    painter.text(QRectF(66, area.top(), 50, area.height()), str(row.number), 26, dim)
    painter.text(QRectF(116, area.top(), 36, area.height()), marker, 20, dim)
    painter.text(QRectF(150, area.top(), 136, area.height()), row.text, 28, colour, ALIGN_RIGHT)
    if row.is_rejected:
        width = painter.fontMetrics().horizontalAdvance(row.text)
        painter.fillRect(QRectF(286 - width - 4, area.center().y(), width + 8, 3), QColor(colour))


def _paint_scroll_bar(painter: ScreenPainter, first_row: int, row_count: int) -> None:
    if row_count <= VISIBLE_ROWS:
        return
    height = ROW_PITCH * VISIBLE_ROWS
    painter.box(QRectF(299, FIRST_ROW_Y + height * first_row / row_count, 5, height * VISIBLE_ROWS / row_count),
                Colour.NEUTRAL, 2)


def _paint_model_laps(painter: ScreenPainter, names: list[str]) -> None:
    """Next to the lines of the corners"""
    _paint_card(painter, LAPS_AREA, "GOOD EXAMPLE")
    height = _corner_row_height(len(names))
    for index, name in enumerate(names):
        area = QRectF(66, CORNER_ROWS.top() + index * height, 220, height)
        painter.text(area, f"T{index + 1}", _corner_text_size(height), Colour.DIM)
        painter.text(area, name, _corner_text_size(height), align=ALIGN_RIGHT)


def _corner_row_height(count: int) -> float:
    return min(CORNER_ROWS.height() / count, MAX_CORNER_ROW_HEIGHT)


def _corner_text_size(row_height: float) -> int:
    return min(26, int(row_height * 0.72))


def _paint_corner_lines(painter: ScreenPainter, view: CornersView, title: str = "WHERE THE TIME WENT") -> None:
    _paint_card(painter, CORNERS_AREA, title if view.has_reference else "TIME IN EACH CORNER")
    if not view.corners:
        painter.text(QRectF(358, 218, 512, 60), "No corners found on this lap", 26, Colour.DIM)
        return

    height = _corner_row_height(len(view.corners))
    differences = [abs(line.difference_ms) for line in view.corners if line.difference_ms is not None]
    scale = MAX_BAR_WIDTH / max(MIN_BAR_SCALE_MS, *differences, 0)
    for index, line in enumerate(view.corners):
        _paint_corner(painter, line, QRectF(358, CORNER_ROWS.top() + index * height, 516, height), scale)
    if view.has_reference:
        painter.fillRect(QRectF(ZERO_X - 2, CORNER_ROWS.top(), 3, height * len(view.corners)), QColor(Colour.DIM))
    painter.text(QRectF(358, 842, 516, 40), view.split, 20, Colour.TEXT)


def _paint_corner(painter: ScreenPainter, line: CornerLine, area: QRectF, scale: float) -> None:
    size = _corner_text_size(area.height())
    colour = Colour.TEXT if line.is_highlighted else Colour.DIM
    painter.text(QRectF(area.left(), area.top(), 70, area.height()), f"T{line.corner_id}", size, colour)
    value_area = QRectF(ZERO_X + 14, area.top(), area.right() - ZERO_X - 14, area.height())
    painter.text(value_area, line.text, size, colour, ALIGN_RIGHT)
    if line.difference_ms is None:
        return

    width = max(abs(line.difference_ms) * scale, MIN_BAR_WIDTH)
    is_neutral = abs(line.difference_ms) <= ON_PACE_THRESHOLD_MS
    x = ZERO_X if line.difference_ms > 0 else ZERO_X - width
    painter.box(QRectF(x, area.top() + area.height() * 0.24, width, area.height() * 0.52),
                Colour.NEUTRAL if is_neutral else difference_colour(line.difference_ms), 3)


def _paint_map(painter: ScreenPainter, view: CornersView) -> None:
    painter.box(MAP_AREA, Colour.CARD)
    to_screen = _map_transform(view.map_line)
    _paint_map_line(painter, [to_screen(position) for position in view.map_line], MAP_COLOUR, 7)
    for mark in view.marks:
        _paint_map_line(painter, [to_screen(position) for position in mark.line], Colour.SLOWER, 13)

    placed: list[QRectF] = []
    for mark in view.marks:
        placed.append(_label_area(to_screen(mark.apex), placed))
        painter.box(placed[-1], MAP_LABEL_COLOUR, 8)
        painter.text(placed[-1], f"T{mark.corner_id}", 20, align=ALIGN_CENTRE)


def _map_transform(line: list[Position]) -> Callable[[Position], QPointF]:
    xs, zs = [x for x, _ in line], [z for _, z in line]
    width, height = max(max(xs) - min(xs), 1), max(max(zs) - min(zs), 1)
    factor = min(MAP_DRAWING_SIZE[0] / width, MAP_DRAWING_SIZE[1] / height)
    middle_x, middle_z = (max(xs) + min(xs)) / 2, (max(zs) + min(zs)) / 2
    centre = MAP_AREA.center()
    return lambda position: QPointF(centre.x() + (position[0] - middle_x) * factor,
                                    centre.y() + (position[1] - middle_z) * factor)


def _paint_map_line(painter: ScreenPainter, points: list[QPointF], colour: str, width: int) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(colour), width, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline(QPolygonF(points))


def _label_area(apex: QPointF, placed: list[QRectF]) -> QRectF:
    """On the apex, or next to it if another label is there"""
    areas = [QRectF(apex.x() - LABEL_WIDTH / 2 + dx, apex.y() - LABEL_HEIGHT / 2 + dy, LABEL_WIDTH, LABEL_HEIGHT)
             for dx, dy in LABEL_OFFSETS]
    free = (area for area in areas if not any(area.intersects(other) for other in placed))
    return next(free, areas[0])


def _paint_advice(painter: ScreenPainter, view: CornersView, title: str = "WORK ON THESE") -> None:
    _paint_card(painter, ADVICE_AREA, title)
    if not view.advice:
        text = "No corner cost you time" if view.has_reference else "Drive another valid lap to compare"
        painter.text(QRectF(942, 670, 508, 60), text, 28, Colour.DIM, weight=MEDIUM)
        return
    for index, advice in enumerate(view.advice):
        y = 670 + index * 70
        painter.text(QRectF(942, y, 80, 60), f"T{advice.corner_id}", 38, Colour.SLOWER)
        painter.text(QRectF(1030, y - 9 if advice.detail else y, 325, 60), advice.text, 32)
        painter.text(QRectF(1030, y + 36, 325, 28), advice.detail, 20, Colour.DIM, weight=MEDIUM)
        painter.text(QRectF(1355, y, 95, 60), advice.difference, 32, align=ALIGN_RIGHT)
