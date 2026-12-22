"""Colours, text and painting helpers shared by all screens. Red is reserved for braking."""

from __future__ import annotations

from enum import StrEnum

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter


class Colour(StrEnum):
    BACKGROUND = "#0b0d10"
    CARD = "#161a20"
    TRACK = "#262c35"  # empty part of a bar, grid lines
    TEXT = "#f4f6f8"
    DIM = "#8b949e"
    NEUTRAL = "#4a525d"  # differences too small to matter
    SELECTED = "#2b4bff"
    FASTER = "#2ee66b"
    SLOWER = "#ffb020"
    BRAKE = "#ff2626"
    THROTTLE = "#ff22ff"
    TYRE_COLD = "#4aa3ff"
    TYRE_WARM = "#ffe14a"


COUNTDOWN = {3: "#5b7bff", 2: "#22e6ff", 1: "#ffffff"}  # seconds before the braking point

# Screens are painted in these units and scaled to the window
DESIGN_WIDTH, DESIGN_HEIGHT = 1512, 945

TYRE_LIMITS_C = ((60, Colour.TYRE_COLD), (80, Colour.FASTER), (90, Colour.TYRE_WARM))
MIN_TEXT_SIZE = 14


def tyre_colour(celsius: float) -> Colour:
    return next((colour for limit, colour in TYRE_LIMITS_C if celsius < limit), Colour.SLOWER)


def difference_colour(milliseconds: float) -> Colour:
    return Colour.FASTER if milliseconds < 0 else Colour.SLOWER


class ScreenPainter(QPainter):
    """Paints in design units, whatever the size of the widget is. Use it as a context manager."""

    def scale_to(self, width: int, height: int) -> None:
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.fillRect(0, 0, width, height, QColor(Colour.BACKGROUND))
        factor = min(width / DESIGN_WIDTH, height / DESIGN_HEIGHT)
        self.translate((width - DESIGN_WIDTH * factor) / 2, (height - DESIGN_HEIGHT * factor) / 2)
        self.scale(factor, factor)

    def box(self, area: QRectF, colour: str, radius: float = 14) -> None:
        self.setPen(Qt.PenStyle.NoPen)
        self.setBrush(QColor(colour))
        self.drawRoundedRect(area, radius, radius)

    def text(
        self,
        area: QRectF,
        text: str,
        size: int,
        colour: str = Colour.TEXT,
        align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
        weight: QFont.Weight = QFont.Weight.Bold,
    ) -> None:
        """One line, centred vertically. It shrinks when it is too wide."""
        font = QFont("Helvetica Neue")
        font.setWeight(weight)
        font.setPixelSize(size)
        self.setFont(font)
        width = self.fontMetrics().horizontalAdvance(text)
        if width > area.width():
            font.setPixelSize(max(MIN_TEXT_SIZE, int(size * area.width() / width)))
            self.setFont(font)
        self.setPen(QColor(colour))
        self.drawText(area, align | Qt.AlignmentFlag.AlignVCenter, text)

    def width_of(self, text: str) -> int:
        """In the font of the text painted last"""
        return self.fontMetrics().horizontalAdvance(text)

    def bar(self, area: QRectF, share: float, colour: str, radius: float = 14) -> None:
        self.box(area, Colour.TRACK, radius)
        if share > 0:
            self.box(QRectF(area.left(), area.top(), area.width() * min(share, 1), area.height()), colour, radius)

    def window_area(self) -> QRectF:
        """The whole widget in design units. It is larger than the design if the shapes differ."""
        inverted, _ = self.transform().inverted()
        return inverted.mapRect(QRectF(self.window()))
