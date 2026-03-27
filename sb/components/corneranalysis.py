from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *

import sb.component
from sb.helpers import msToTime
from sb.analysis.corner_segmenter import segment_corners
from sb.analysis.lap_comparator import compare_corners, CornerDelta

COLUMNS = ["T#", "Entry", "Apex", "Exit", "Time", "\u0394 Time", "\u0394 Brake", "Tip"]
GREEN = QColor("#0f0")
RED = QColor("#f00")
YELLOW = QColor("#ff0")

LOSS_CLASSIFICATIONS = {"BRAKED EARLY", "SLOW APEX", "SLOW ENTRY", "SLOW EXIT", "LOST TIME"}
GAIN_CLASSIFICATIONS = {"GAINED TIME", "ON PACE"}


class CornerAnalysis(sb.component.Component):
    @staticmethod
    def description():
        return "Corner-by-corner lap analysis with time deltas"

    @staticmethod
    def actions():
        return {}

    def __init__(self, cfg, data, callbacks):
        super().__init__(cfg, data, callbacks)
        self.last_deltas: list[CornerDelta] = []
        self.last_corners = []
        self.lap_number: int = 0

    def getWidget(self):
        self.scrollArea = QScrollArea()
        self.scrollArea.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scrollArea.setFrameShape(QFrame.Shape.NoFrame)
        self.scrollArea.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scrollArea.setWidgetResizable(True)

        self.contentWidget = QWidget()
        self.mainLayout = QVBoxLayout(self.contentWidget)
        self.mainLayout.setContentsMargins(20, 20, 20, 20)
        self.mainLayout.setSpacing(20)

        self.summaryLabel = QLabel("No data yet")
        font = self.summaryLabel.font()
        font.setPointSize(self.fontSizeLarge())
        font.setBold(True)
        self.summaryLabel.setFont(font)
        pal = self.summaryLabel.palette()
        pal.setColor(self.summaryLabel.foregroundRole(), self.cfg.foregroundColor)
        self.summaryLabel.setPalette(pal)
        self.mainLayout.addWidget(self.summaryLabel)

        self.cornerTable = QTableWidget()
        self.cornerTable.setColumnCount(len(COLUMNS))
        self.cornerTable.setHorizontalHeaderLabels(COLUMNS)
        self.cornerTable.horizontalHeader().setStretchLastSection(True)
        self.cornerTable.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.cornerTable.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.cornerTable.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        font = self.cornerTable.font()
        font.setPointSize(self.fontSizeSmall())
        self.cornerTable.setFont(font)

        headerFont = self.cornerTable.horizontalHeader().font()
        headerFont.setBold(True)
        headerFont.setPointSize(self.fontSizeSmall())
        self.cornerTable.horizontalHeader().setFont(headerFont)

        pal = self.cornerTable.palette()
        pal.setColor(self.cornerTable.backgroundRole(), self.cfg.backgroundColor)
        pal.setColor(self.cornerTable.foregroundRole(), self.cfg.foregroundColor)
        self.cornerTable.setPalette(pal)

        self.mainLayout.addWidget(self.cornerTable)
        self.mainLayout.addStretch()

        self.scrollArea.setWidget(self.contentWidget)
        self.updateDisplay()
        return self.scrollArea

    def completedLap(self, curPoint, lastLap, isFullLap):
        if not isFullLap or not lastLap.valid:
            return

        corners = segment_corners(lastLap.points)
        if not corners:
            return

        self.last_corners = corners
        self.lap_number = len(self.data.previousLaps)

        best_lap = None
        if self.data.bestLap >= 0:
            best_lap = self.data.previousLaps[self.data.bestLap]

        self.last_deltas = compare_corners(corners, lastLap, best_lap)
        self.updateDisplay()

        if self.last_deltas:
            worst = max(self.last_deltas, key=lambda d: d.time_delta_ms)
            if worst.time_delta_ms > 50:
                msg = f"T{worst.corner_id}: {worst.classification}"
                QTimer.singleShot(1500, lambda: self.callbacks.showUiMsg(msg, 3))

    def newSession(self):
        self.last_deltas = []
        self.last_corners = []
        self.updateDisplay()

    def updateDisplay(self):
        if not hasattr(self, 'summaryLabel'):
            return

        if not self.last_corners:
            self.summaryLabel.setText("No laps completed yet")
            self.cornerTable.setRowCount(0)
            return

        num_corners = len(self.last_corners)
        if self.last_deltas:
            total_delta_ms = sum(d.time_delta_ms for d in self.last_deltas)
            sign = "+" if total_delta_ms >= 0 else ""
            self.summaryLabel.setText(
                f"Lap {self.lap_number}: {num_corners} corners | vs Best: {sign}{total_delta_ms/1000:.3f}s"
            )
        else:
            self.summaryLabel.setText(
                f"Lap {self.lap_number}: {num_corners} corners"
            )

        delta_by_id = {d.corner_id: d for d in self.last_deltas}
        worst_corner_id = None
        if self.last_deltas:
            worst_corner_id = max(self.last_deltas, key=lambda d: d.time_delta_ms).corner_id

        self.cornerTable.setRowCount(num_corners)
        for row, corner in enumerate(self.last_corners):
            delta = delta_by_id.get(corner.corner_id)
            is_worst = corner.corner_id == worst_corner_id
            self._populate_row(row, corner, delta, is_worst)

        self.cornerTable.resizeColumnsToContents()

    def _populate_row(self, row, corner, delta, is_worst):
        items = [
            self._make_item(f"T{corner.corner_id}"),
            self._make_item(f"{corner.entry_speed:.0f}"),
            self._make_item(f"{corner.apex_speed:.0f}"),
            self._make_item(f"{corner.exit_speed:.0f}"),
            self._make_item(f"{corner.time_ms/1000:.3f}s"),
            self._make_delta_time_item(delta),
            self._make_delta_brake_item(delta),
            self._make_tip_item(delta),
        ]

        for col, item in enumerate(items):
            if is_worst and delta is not None and delta.time_delta_ms > 50:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.cornerTable.setItem(row, col, item)

    def _make_item(self, text):
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return item

    def _make_delta_time_item(self, delta):
        if delta is None:
            return self._make_item("\u2014")

        ms = delta.time_delta_ms
        sign = "+" if ms >= 0 else ""
        item = self._make_item(f"{sign}{ms/1000:.3f}s")

        if ms > 0:
            item.setForeground(RED)
        elif ms < 0:
            item.setForeground(GREEN)
        else:
            item.setForeground(YELLOW)

        return item

    def _make_delta_brake_item(self, delta):
        if delta is None:
            return self._make_item("\u2014")

        m = delta.brake_point_delta_m
        sign = "+" if m > 0 else ""
        item = self._make_item(f"{sign}{m:.1f}m")

        if m < 0:
            item.setForeground(RED)
        elif m > 0:
            item.setForeground(GREEN)
        else:
            item.setForeground(YELLOW)

        return item

    def _make_tip_item(self, delta):
        if delta is None:
            return self._make_item("\u2014")

        item = self._make_item(delta.classification)

        if delta.classification in GAIN_CLASSIFICATIONS:
            item.setForeground(GREEN)
        elif delta.classification in LOSS_CLASSIFICATIONS:
            item.setForeground(RED)

        return item

    def defaultTitle(self):
        return "Corner Analysis"

sb.component.componentLibrary['CornerAnalysis'] = CornerAnalysis
