"""The Drive screen, with the Pit view while the car is in the pit."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QFont, QPaintEvent
from PyQt6.QtWidgets import QWidget

from sb.ui.drive_view import NO_SIGNAL, DriveView, Edges, FuelPanel, PitView, TipText, Trend
from sb.ui.fuel import Need
from sb.ui.theme import COUNTDOWN, DESIGN_HEIGHT, DESIGN_WIDTH, Colour, ScreenPainter, tyre_colour

EDGE_WIDTH, FRAME_HEIGHT = 96, 40
INSTRUCTION = QRectF(116, 150, DESIGN_WIDTH - 232, 745)  # nearly the whole screen, to be read at a glance
CORNER_HEIGHT = 185
EDGE_IDLE = "#14181e"
WHEEL_BACKGROUND = "#0f1216"
MARGIN = 140  # of the content between the edges
CONTENT_WIDTH = DESIGN_WIDTH - 2 * MARGIN
PIT_MARGIN = 48
PIT_WIDTH = DESIGN_WIDTH - 2 * PIT_MARGIN
WHEELS = ("FL", "FR", "RL", "RR")
VOICE_BARS, VOICE_IDLE_BAR = (16, 34, 24, 42, 20), 6

TREND_COLOURS = {
    Trend.UNKNOWN: Colour.DIM,
    Trend.EVEN: Colour.TEXT,
    Trend.FASTER: Colour.FASTER,
    Trend.SLOWER: Colour.SLOWER,
}
ADVICE_COLOURS = {Need.UNKNOWN: Colour.DIM, Need.NOTHING: Colour.FASTER, Need.FUEL: Colour.SLOWER}
CENTRE, RIGHT = Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignRight
MEDIUM = QFont.Weight.Medium


class DriveScreen(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._view: DriveView | PitView | None = None
        self._said: str | None = None
        self._has_engineer = False

    def show_view(self, view: DriveView | PitView) -> None:
        if view != self._view:
            self._view = view
            self.update()

    def show_engineer(self, text: str | None, is_on: bool) -> None:
        """What the engineer says right now, None while there is silence"""
        if (text, is_on) != (self._said, self._has_engineer):
            self._said, self._has_engineer = text, is_on
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with ScreenPainter(self) as painter:
            painter.scale_to(self.width(), self.height())
            if isinstance(self._view, PitView):
                _paint_pit(painter, self._view)
                _paint_voice(painter, QRectF(40, 840, DESIGN_WIDTH - 80, 76), self._said, self._has_engineer)
            elif self._view is not None:
                _paint_drive(painter, self._view)
                if self._view.is_panel_shown:  # the large instructions need the room
                    _paint_voice(painter, QRectF(MARGIN, 800, CONTENT_WIDTH, 76), self._said, self._has_engineer)


def _paint_drive(painter: ScreenPainter, view: DriveView) -> None:
    _paint_edges(painter, view.edges)
    _paint_header(painter, view)
    if view.is_panel_shown:
        _paint_difference(painter, view, QRectF(MARGIN, 124, CONTENT_WIDTH, 230), 240)
        width = (CONTENT_WIDTH - 28) / 2
        _paint_tyres(painter, QRectF(MARGIN, 410, width, 356), view.tyres)
        _paint_fuel(painter, QRectF(MARGIN + width + 28, 410, width, 356), view.fuel)
        return

    difference = view.difference
    painter.text(QRectF(DESIGN_WIDTH / 2 - 200, 52, 400, 80), difference.text, 92, TREND_COLOURS[difference.trend], CENTRE)
    _paint_instruction(painter, view)


def _paint_instruction(painter: ScreenPainter, view: DriveView) -> None:
    second = view.edges.second
    if view.edges.is_braking:
        painter.text(INSTRUCTION, "BRAKE", 400, Colour.BRAKE, CENTRE)
    elif view.tip is not None:
        _paint_tip(painter, view.tip, second)
    elif second is not None:
        painter.text(INSTRUCTION, str(second), 640, COUNTDOWN[second], CENTRE)


def _paint_tip(painter: ScreenPainter, tip: TipText, second: int | None) -> None:
    corner = QRectF(INSTRUCTION.left(), INSTRUCTION.top(), INSTRUCTION.width(), CORNER_HEIGHT)
    if second is not None:
        half = corner.width() / 2
        painter.text(corner.adjusted(half, 0, 0, 0), str(second), 190, COUNTDOWN[second], CENTRE)
        corner.setWidth(half)
    painter.text(corner, tip.corner, 170, Colour.TYRE_COLD, CENTRE)

    height = (INSTRUCTION.height() - CORNER_HEIGHT) / len(tip.lines)
    for index, line in enumerate(tip.lines):
        top = INSTRUCTION.top() + CORNER_HEIGHT + index * height
        painter.text(QRectF(INSTRUCTION.left(), top, INSTRUCTION.width(), height), line, 280, align=CENTRE)


def _paint_edges(painter: ScreenPainter, edges: Edges) -> None:
    """Up to the border of the window, also when its shape differs from the design"""
    window = painter.window_area()
    sides = [
        QRectF(window.left(), window.top(), EDGE_WIDTH - window.left(), window.height()),
        QRectF(DESIGN_WIDTH - EDGE_WIDTH, window.top(), window.right() - DESIGN_WIDTH + EDGE_WIDTH, window.height()),
    ]
    colour = Colour.BRAKE if edges.is_braking else Colour.THROTTLE if edges.is_throttle_point else EDGE_IDLE
    for side in sides:
        painter.box(side, colour, 0)
        if edges.second is not None:
            height = side.height() * edges.filled
            painter.box(QRectF(side.left(), side.bottom() - height, side.width(), height), COUNTDOWN[edges.second], 0)

    if edges.is_braking:
        bottom = DESIGN_HEIGHT - FRAME_HEIGHT
        painter.box(QRectF(window.left(), window.top(), window.width(), FRAME_HEIGHT - window.top()), colour, 0)
        painter.box(QRectF(window.left(), bottom, window.width(), window.bottom() - bottom), colour, 0)


def _paint_header(painter: ScreenPainter, view: DriveView) -> None:
    painter.text(QRectF(MARGIN, 52, 400, 80), view.standing, 76)
    if view.field:
        painter.text(QRectF(MARGIN + painter.width_of(view.standing) + 26, 68, 200, 60), view.field, 36, Colour.DIM)
    if view.notice:
        _paint_notice(painter, QRectF(DESIGN_WIDTH / 2 - 150, 60, 300, 60), view.notice)

    right = QRectF(MARGIN + CONTENT_WIDTH - 400, 52, 400, 80)
    if view.warning is None or view.is_panel_shown:
        painter.text(right, view.distance, 44, align=RIGHT)
        return
    painter.text(QRectF(right.left(), 46, 400, 44), view.warning.label, 30, Colour.DIM, RIGHT)
    painter.text(QRectF(right.left(), 86, 400, 64), view.warning.value, 58, Colour.SLOWER, RIGHT)


def _paint_notice(painter: ScreenPainter, area: QRectF, text: str) -> None:
    is_alarm = text == NO_SIGNAL
    painter.box(area, Colour.SLOWER if is_alarm else Colour.TRACK)
    painter.text(area.adjusted(16, 0, -16, 0), text, 34, Colour.BACKGROUND if is_alarm else Colour.TEXT, CENTRE)


def _paint_difference(painter: ScreenPainter, view: DriveView, area: QRectF, size: int) -> None:
    difference = view.difference
    painter.text(area, difference.text, size, TREND_COLOURS[difference.trend], CENTRE)
    caption = QRectF(area.left(), area.bottom() - 4, area.width(), 40)
    painter.text(caption, difference.reference, 28, Colour.DIM, CENTRE)


def _paint_tyres(painter: ScreenPainter, card: QRectF, tyres: tuple[int, ...]) -> None:
    painter.box(card, Colour.CARD)
    painter.text(QRectF(card.left() + 28, card.top() + 14, 300, 36), "TYRES °C", 24, Colour.DIM)
    width = (card.width() - 60) / 2
    for index, (wheel, celsius) in enumerate(zip(WHEELS, tyres)):
        left = card.left() + 24 + index % 2 * (width + 12)
        area = QRectF(left, card.top() + 58 + index // 2 * 146, width, 134)
        _paint_tyre(painter, area, wheel, celsius)


def _paint_tyre(painter: ScreenPainter, area: QRectF, wheel: str, celsius: int) -> None:
    size = 104 if area.height() > 100 else 64
    painter.box(area, WHEEL_BACKGROUND, 12)
    painter.box(QRectF(area.left(), area.top(), 14, area.height()), tyre_colour(celsius), 6)
    painter.text(QRectF(area.left() + 30, area.top(), 60, area.height()), wheel, 26, Colour.DIM)
    value = QRectF(area.left() + 80, area.top(), area.width() - 104, area.height())
    painter.text(value, str(celsius), size, tyre_colour(celsius), RIGHT)


def _paint_fuel(painter: ScreenPainter, card: QRectF, fuel: FuelPanel | None) -> None:
    painter.box(card, Colour.CARD)
    left, top, width = card.left() + 28, card.top(), card.width() - 56
    painter.text(QRectF(left, top + 14, 300, 36), "FUEL", 24, Colour.DIM)
    if fuel is None:
        return
    colour = Colour.SLOWER if fuel.is_short else Colour.FASTER
    painter.text(QRectF(left, top + 50, width * 0.58, 130), fuel.percent, 124)
    painter.text(QRectF(left + width * 0.6, top + 50, width * 0.4, 130), fuel.laps, 56, align=RIGHT)
    painter.bar(QRectF(left, top + 192, width, 30), fuel.level, colour, 10)
    painter.text(QRectF(left, top + 236, width, 54), fuel.balance, 38, colour if fuel.laps else Colour.DIM)
    painter.text(QRectF(left, top + 292, width, 44), fuel.per_lap, 28, Colour.DIM, weight=MEDIUM)


def _paint_pit(painter: ScreenPainter, view: PitView) -> None:
    painter.box(QRectF(0, 0, DESIGN_WIDTH, 110), Colour.SELECTED, 0)
    painter.text(QRectF(PIT_MARGIN, 0, 420, 110), "PIT STOP", 64)
    painter.text(QRectF(DESIGN_WIDTH - 568, 0, 520, 110), view.standing, 48, align=RIGHT)
    if view.notice:
        _paint_notice(painter, QRectF(DESIGN_WIDTH / 2 - 240, 25, 300, 60), view.notice)

    painter.text(QRectF(PIT_MARGIN, 134, 900, 50), "FUEL NOW", 34, Colour.DIM)
    painter.text(QRectF(PIT_MARGIN, 180, 960, 230), view.fuel_laps, 210)
    painter.text(QRectF(1020, 134, 444, 50), "LAPS LEFT", 34, Colour.DIM, RIGHT)
    painter.text(QRectF(1020, 180, 444, 230), view.laps_left, 210, align=RIGHT)
    _paint_tank(painter, view)

    painter.text(QRectF(PIT_MARGIN, 562, PIT_WIDTH, 120), view.advice.text, 88, ADVICE_COLOURS[view.advice.need])
    _paint_pit_tyres(painter, view)


def _paint_tank(painter: ScreenPainter, view: PitView) -> None:
    tank = QRectF(PIT_MARGIN, 450, PIT_WIDTH, 90)
    painter.bar(tank, view.fuel_level, Colour.FASTER)
    filled = tank.width() * view.fuel_level
    has_room_inside = filled > 180
    if has_room_inside:
        painter.text(QRectF(tank.left(), tank.top(), filled - 20, 90), view.fuel_percent, 56, Colour.BACKGROUND, RIGHT)
    else:
        painter.text(QRectF(tank.left() + filled + 20, tank.top(), 200, 90), view.fuel_percent, 56)
    if tank.width() - filled > 320:
        painter.text(tank.adjusted(0, 0, -20, 0), view.full_tank, 34, Colour.DIM, RIGHT)


def _paint_pit_tyres(painter: ScreenPainter, view: PitView) -> None:
    text, colour = ("NEW TYRES", Colour.FASTER) if view.has_new_tyres else ("Same tyres", Colour.DIM)
    painter.text(QRectF(PIT_MARGIN, 710, 380, 100), text, 58, colour)
    for index, (wheel, celsius) in enumerate(zip(WHEELS, view.tyres)):
        _paint_tyre(painter, QRectF(472 + index * 250, 714, 242, 92), wheel, celsius)


def _paint_voice(painter: ScreenPainter, area: QRectF, said: str | None, is_on: bool) -> None:
    painter.box(area, Colour.CARD)
    for index, height in enumerate(VOICE_BARS):
        height = height if said else VOICE_IDLE_BAR
        bar = QRectF(area.left() + 26 + index * 11, area.center().y() - height / 2, 6, height)
        painter.box(bar, Colour.FASTER if said else Colour.DIM, 3)
    text, colour = (f"“{said}”", Colour.TEXT) if said else ("Engineer quiet" if is_on else "Engineer off", Colour.DIM)
    painter.text(area.adjusted(104, 0, -176, 0), text, 32, colour, weight=MEDIUM)
