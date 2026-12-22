"""Fuel and tyres part of the Review screen: stints, fuel left and tyre temperature per lap."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPen, QPolygonF

from sb.ui.report import NO_VALUE, WHEELS, FuelTyresView, StintRow
from sb.ui.theme import DESIGN_WIDTH, TYRE_LIMITS_C, Colour, ScreenPainter

STOP_LINE_COLOUR = "#7f9bff"
WHEEL_COLOURS = (Colour.TYRE_COLD, Colour.SLOWER, Colour.DIM, Colour.TEXT)
HOT_TYRE_C = TYRE_LIMITS_C[-1][0]
LOW_FUEL_PERCENT = 15

LEFT, WIDTH = 40, DESIGN_WIDTH - 80
TOP, BOTTOM, GAP = 160, 890, 16
TABLE_HEAD_HEIGHT, TABLE_PADDING = 46, 6
ROW_HEIGHT, MAX_ROWS_HEIGHT, MIN_ROW_HEIGHT = 42, 300, 22
ROW_TEXT_SIZE = 27
CHART_LEFT, CHART_RIGHT = 110, DESIGN_WIDTH - 70
CHART_HEAD_HEIGHT, CHART_FOOT_HEIGHT = 56, 22
BAR_SHARE = 0.62
TEMPERATURE_STEP_C = 20
MAX_TICKS = 5

ALIGN_LEFT, ALIGN_RIGHT = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight


@dataclass(frozen=True)
class Column:
    title: str
    x: int  # left or right edge, depending on the alignment
    align: Qt.AlignmentFlag = ALIGN_RIGHT


COLUMNS = (
    Column("STINT", 64, ALIGN_LEFT), Column("LAPS", 240), Column("TYRES", 300, ALIGN_LEFT),
    Column("FUEL USE", 700), Column("FUEL ADDED", 890), Column("HOTTEST", 1080),
    Column("BEST LAP", 1270), Column("STOPPED", 1440),
)


@dataclass(frozen=True)
class Chart:
    """Turns laps and values into positions"""

    area: QRectF
    lap_count: int
    low: float
    high: float

    @property
    def lap_width(self) -> float:
        return (CHART_RIGHT - CHART_LEFT) / self.lap_count

    def x(self, laps: float) -> float:
        return CHART_LEFT + laps * self.lap_width

    def y(self, value: float) -> float:
        bottom = self.area.bottom() - CHART_FOOT_HEIGHT
        height = bottom - self.area.top() - CHART_HEAD_HEIGHT
        return bottom - (value - self.low) / (self.high - self.low) * height


def paint_fuel_tyres(painter: ScreenPainter, view: FuelTyresView) -> None:
    max_rows = MAX_ROWS_HEIGHT // MIN_ROW_HEIGHT
    rows = view.stints[-max_rows:]
    row_height = min(ROW_HEIGHT, MAX_ROWS_HEIGHT / len(rows))
    table = QRectF(LEFT, TOP, WIDTH, TABLE_HEAD_HEIGHT + row_height * len(rows) + TABLE_PADDING)
    _paint_table(painter, table, rows, row_height)

    chart_top = table.bottom() + GAP
    chart_height = (BOTTOM - chart_top - GAP) / 2
    _paint_fuel(painter, QRectF(LEFT, chart_top, WIDTH, chart_height), view)
    _paint_temperatures(painter, QRectF(LEFT, chart_top + chart_height + GAP, WIDTH, chart_height), view)


def _paint_table(painter: ScreenPainter, area: QRectF, rows: list[StintRow], row_height: float) -> None:
    painter.box(area, Colour.CARD)
    for column in COLUMNS:
        painter.text(_cell(column, area.top() + 10, 34), column.title, 20, Colour.DIM, column.align)

    size = min(ROW_TEXT_SIZE, int(row_height * 0.75))
    for index, row in enumerate(rows):
        y = area.top() + TABLE_HEAD_HEIGHT + index * row_height
        for column, (text, colour) in zip(COLUMNS, _row_cells(row)):
            painter.text(_cell(column, y, row_height), text, size, colour, column.align)


def _cell(column: Column, y: float, height: float) -> QRectF:
    width = 170
    return QRectF(column.x if column.align is ALIGN_LEFT else column.x - width, y, width, height)


def _row_cells(row: StintRow) -> list[tuple[str, Colour]]:
    is_hot = row.hottest_celsius is not None and row.hottest_celsius > HOT_TYRE_C
    cells = [
        (str(row.number), Colour.TEXT),
        (row.laps, Colour.TEXT),
        (row.tyres, Colour.FASTER if row.tyres == "New" else Colour.DIM),
        (row.fuel_use, Colour.TEXT),
        (row.fuel_added, Colour.TEXT),
        (row.hottest, Colour.SLOWER if is_hot else Colour.TEXT),
        (row.best_lap, Colour.TEXT),
        (row.stopped, Colour.TEXT),
    ]
    return [(text, Colour.DIM if text == NO_VALUE else colour) for text, colour in cells]


def _paint_fuel(painter: ScreenPainter, area: QRectF, view: FuelTyresView) -> None:
    chart = Chart(area, len(view.fuel_percent), 0, 100)
    _paint_chart_frame(painter, chart, "FUEL LEFT AFTER EACH LAP", (0, 50, 100), "%")
    _paint_stops(painter, chart, view.stops)
    width = min(chart.lap_width * BAR_SHARE, 60)
    for index, percent in enumerate(view.fuel_percent):
        top = chart.y(min(percent, 100))
        colour = Colour.SLOWER if percent < LOW_FUEL_PERCENT else Colour.FASTER
        painter.box(QRectF(chart.x(index + 0.5) - width / 2, top, width, chart.y(0) - top), colour, 3)


def _paint_temperatures(painter: ScreenPainter, area: QRectF, view: FuelTyresView) -> None:
    low, high = _temperature_range(view.temperatures)
    step = TEMPERATURE_STEP_C * math.ceil((high - low) / TEMPERATURE_STEP_C / (MAX_TICKS - 1))
    chart = Chart(area, len(view.temperatures), low, high)
    _paint_chart_frame(painter, chart, "AVERAGE TYRE TEMPERATURE PER LAP", range(low, high + 1, step), "°")
    _paint_stops(painter, chart, view.stops)
    for wheel, colour in enumerate(WHEEL_COLOURS):
        points = [QPointF(chart.x(index + 0.5), chart.y(lap[wheel])) for index, lap in enumerate(view.temperatures)]
        _paint_line(painter, points, colour)
        legend_x = 1130 + wheel * 82
        painter.box(QRectF(legend_x, area.top() + 16, 18, 8), colour, 4)
        painter.text(QRectF(legend_x + 24, area.top() + 4, 50, 32), WHEELS[wheel], 20)


def _temperature_range(temperatures: list[tuple[float, ...]]) -> tuple[int, int]:
    values = [value for lap in temperatures for value in lap]
    low = math.floor(min(values) / TEMPERATURE_STEP_C) * TEMPERATURE_STEP_C
    high = math.ceil(max(values) / TEMPERATURE_STEP_C) * TEMPERATURE_STEP_C
    return low, max(high, low + 2 * TEMPERATURE_STEP_C)


def _paint_line(painter: ScreenPainter, points: list[QPointF], colour: Colour) -> None:
    if len(points) == 1:
        painter.box(QRectF(points[0].x() - 6, points[0].y() - 6, 12, 12), colour, 6)
        return
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(colour), 4))
    painter.drawPolyline(QPolygonF(points))


def _paint_chart_frame(
    painter: ScreenPainter, chart: Chart, title: str, ticks: tuple[int, ...] | range, unit: str
) -> None:
    painter.box(chart.area, Colour.CARD)
    painter.text(QRectF(64, chart.area.top() + 8, 700, 34), title, 20, Colour.DIM)
    for tick in ticks:
        y = chart.y(tick)
        painter.setPen(QPen(QColor(Colour.TRACK), 2))
        painter.drawLine(QPointF(CHART_LEFT, y), QPointF(CHART_RIGHT, y))
        painter.text(QRectF(46, y - 14, 56, 28), f"{tick}{unit}", 18, Colour.DIM, ALIGN_RIGHT, QFont.Weight.Medium)


def _paint_stops(painter: ScreenPainter, chart: Chart, stops: list[int]) -> None:
    painter.setPen(QPen(QColor(STOP_LINE_COLOUR), 2, Qt.PenStyle.DashLine))
    for laps in stops:
        x = chart.x(laps)
        painter.drawLine(QPointF(x, chart.y(chart.high) - 12), QPointF(x, chart.y(chart.low)))
