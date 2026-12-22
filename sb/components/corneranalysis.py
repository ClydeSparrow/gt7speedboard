from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *

import sb.component
from sb.analysis.corner_report import (
    COLUMNS,
    CornerRow,
    Tone,
    biggest_loss_message,
    build_rows,
    format_seconds_delta,
    lap_split_text,
)
from sb.analysis.lap_comparator import LapComparison

TONE_COLORS = {
    Tone.NEUTRAL: QColor("#aaa"),
    Tone.GAIN: QColor("#0f0"),
    Tone.LOSS: QColor("#ff6b6b"),
}
PAGE_MARGIN = 12
MIN_FONT_POINT_SIZE = 12
MAX_ROW_LINE_HEIGHTS = 2.0
CELL_PADDING_CHARS = 2
MESSAGE_DELAY_MS = 1500
MESSAGE_DURATION_S = 3


class CornerTable(QTableWidget):
    """Display-only table that sizes its rows and font so that all corners are visible."""

    def __init__(self, cfg, preferred_point_size: int) -> None:
        super().__init__(0, len(COLUMNS))
        self.preferred_point_size = preferred_point_size
        self.highlight = QBrush(cfg.brightBackgroundColor)
        self.setHorizontalHeaderLabels(COLUMNS)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(1)
        self.horizontalHeader().setMinimumSectionSize(1)
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setSectionsClickable(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._apply_colors(cfg)

    def _apply_colors(self, cfg) -> None:
        background, foreground = cfg.backgroundColor.name(), cfg.foregroundColor.name()
        grid = cfg.brightBackgroundColor.lighter(150).name()
        # The native macOS header ignores the palette
        self.setStyleSheet(
            f"QTableWidget {{ background: {background}; color: {foreground};"
            f" gridline-color: {grid}; border: none; }}"
            f"QHeaderView, QHeaderView::section {{ background: {background}; color: {foreground};"
            f" border: none; }}"
            f"QHeaderView::section {{ border-bottom: 2px solid {foreground}; }}"
        )

    def show_rows(self, rows: list[CornerRow]) -> None:
        self.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, cell in enumerate(row.cells):
                item = QTableWidgetItem(cell.text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if cell.tone in TONE_COLORS:
                    item.setForeground(TONE_COLORS[cell.tone])
                if row.highlighted:
                    item.setBackground(self.highlight)
                self.setItem(index, column, item)
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Uses the largest font, up to the preferred one, with which everything fits."""
        font = self.font()
        font.setBold(True)
        smallest = min(MIN_FONT_POINT_SIZE, self.preferred_point_size)
        for point_size in range(self.preferred_point_size, smallest - 1, -1):
            font.setPointSize(point_size)
            metrics = QFontMetrics(font)
            widths = self._column_widths(metrics)
            rows_height = self.height() - self._header_height(metrics)
            if sum(widths) <= self.width() and self.rowCount() * metrics.height() <= rows_height:
                break
        self._apply_layout(font, widths, rows_height)

    def _apply_layout(self, bold_font: QFont, widths: list[int], rows_height: int) -> None:
        metrics = QFontMetrics(bold_font)
        self.horizontalHeader().setFixedHeight(self._header_height(metrics))
        for column, width in enumerate(widths):
            self.setColumnWidth(column, width)
            # The style sheet overrides a font set on the header itself
            self.horizontalHeaderItem(column).setFont(bold_font)

        plain_font = QFont(bold_font)
        plain_font.setBold(False)
        tallest = int(metrics.height() * MAX_ROW_LINE_HEIGHTS)
        row_height = min(max(rows_height // max(self.rowCount(), 1), metrics.height()), tallest)
        for row in range(self.rowCount()):
            self.setRowHeight(row, row_height)
            for column in range(self.columnCount()):
                item = self.item(row, column)
                item.setFont(bold_font if item.background() == self.highlight else plain_font)

    def _column_widths(self, metrics: QFontMetrics) -> list[int]:
        padding = CELL_PADDING_CHARS * metrics.horizontalAdvance("0")
        return [
            padding + max(metrics.horizontalAdvance(text) for text in (
                title, *(self.item(row, column).text() for row in range(self.rowCount()))))
            for column, title in enumerate(COLUMNS)
        ]

    @staticmethod
    def _header_height(metrics: QFontMetrics) -> int:
        return round(metrics.height() * 1.25)


class CornerAnalysis(sb.component.Component):
    @staticmethod
    def description():
        return "Corner-by-corner lap analysis with time deltas"

    @staticmethod
    def actions():
        return {}

    def __init__(self, cfg, data, callbacks):
        super().__init__(cfg, data, callbacks)
        self.comparison: LapComparison | None = None
        self.lap_number: int = 0
        self.lap_delta_ms: float = 0.0

    def getWidget(self):
        page = QWidget()
        page.setAutoFillBackground(True)
        pal = page.palette()
        pal.setColor(QPalette.ColorRole.Window, self.cfg.backgroundColor)
        pal.setColor(QPalette.ColorRole.WindowText, self.cfg.foregroundColor)
        page.setPalette(pal)

        layout = QVBoxLayout(page)
        layout.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
        layout.setSpacing(PAGE_MARGIN // 2)
        self.summaryLabel = self._make_label(self.fontSizeLarge(), pal)
        self.splitLabel = self._make_label(self.fontSizeSmall(), pal)
        self.cornerTable = CornerTable(self.cfg, self.fontSizeSmall())
        layout.addWidget(self.summaryLabel)
        layout.addWidget(self.splitLabel)
        layout.addWidget(self.cornerTable, 1)
        self.updateDisplay()
        return page

    def _make_label(self, point_size: int, palette: QPalette) -> QLabel:
        label = QLabel()
        label.setPalette(palette)
        label.setWordWrap(True)
        font = label.font()
        font.setPointSize(point_size)
        font.setBold(True)
        label.setFont(font)
        return label

    def completedLap(self, curPoint, lastLap, isFullLap):
        if not isFullLap or not lastLap.valid:
            return

        best_lap = None
        if self.data.bestLap >= 0:
            best_lap = self.data.previousLaps[self.data.bestLap]

        comparison = self.data.cornerComparer.compare(lastLap, best_lap)
        if comparison.corner_count == 0:
            return

        self.comparison = comparison
        self.lap_number = len(self.data.previousLaps)
        if best_lap is not None:
            # lastLap has no lap time, only the stored copy does
            self.lap_delta_ms = self.data.previousLaps[-1].time - best_lap.time
        self.updateDisplay()

        msg = biggest_loss_message(comparison.deltas)
        if msg is not None:
            QTimer.singleShot(MESSAGE_DELAY_MS, lambda: self.callbacks.showUiMsg(msg, MESSAGE_DURATION_S))

    def newSession(self):
        self.comparison = None
        self.updateDisplay()

    def updateDisplay(self):
        if not hasattr(self, 'summaryLabel'):
            return

        summary, split = self._heading()
        self.summaryLabel.setText(summary)
        self.splitLabel.setText(split)
        self.cornerTable.show_rows(build_rows(self.comparison) if self.comparison else [])

    def _heading(self) -> tuple[str, str]:
        if self.comparison is None:
            return "No laps completed yet", ""
        if not self.comparison.has_reference:
            return f"Lap {self.lap_number}: {self.comparison.corner_count} corners", "No best lap to compare with yet"
        return (
            f"Lap {self.lap_number}: {format_seconds_delta(self.lap_delta_ms)} vs best",
            lap_split_text(self.lap_delta_ms, self.comparison),
        )

    def defaultTitle(self):
        return "Corner Analysis"

sb.component.componentLibrary['CornerAnalysis'] = CornerAnalysis
