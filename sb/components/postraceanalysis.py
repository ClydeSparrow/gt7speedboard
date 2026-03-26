from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *

import statistics
import sb.component
from sb.helpers import msToTime

class PostRaceAnalysis(sb.component.Component):
    @staticmethod
    def description():
        return "Post-race session analysis with lap times and statistics"

    @staticmethod
    def actions():
        return {}

    def __init__(self, cfg, data, callbacks):
        super().__init__(cfg, data, callbacks)
        self.sessionData = []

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

        self.summaryLabel = QLabel("Session Summary")
        font = self.summaryLabel.font()
        font.setPointSize(self.fontSizeLarge())
        font.setBold(True)
        self.summaryLabel.setFont(font)
        pal = self.summaryLabel.palette()
        pal.setColor(self.summaryLabel.foregroundRole(), self.cfg.foregroundColor)
        self.summaryLabel.setPalette(pal)
        self.mainLayout.addWidget(self.summaryLabel)

        self.statsLabel = QLabel("")
        font = self.statsLabel.font()
        font.setPointSize(self.fontSizeNormal())
        self.statsLabel.setFont(font)
        pal = self.statsLabel.palette()
        pal.setColor(self.statsLabel.foregroundRole(), self.cfg.foregroundColor)
        self.statsLabel.setPalette(pal)
        self.statsLabel.setTextFormat(Qt.TextFormat.RichText)
        self.mainLayout.addWidget(self.statsLabel)

        self.tableLabel = QLabel("Lap Times")
        font = self.tableLabel.font()
        font.setPointSize(self.fontSizeNormal())
        font.setBold(True)
        self.tableLabel.setFont(font)
        pal = self.tableLabel.palette()
        pal.setColor(self.tableLabel.foregroundRole(), self.cfg.foregroundColor)
        self.tableLabel.setPalette(pal)
        self.mainLayout.addWidget(self.tableLabel)

        self.lapTable = QTableWidget()
        self.lapTable.setColumnCount(4)
        self.lapTable.setHorizontalHeaderLabels(["Lap", "Time", "Delta to Best", "Status"])
        self.lapTable.horizontalHeader().setStretchLastSection(True)
        self.lapTable.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.lapTable.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.lapTable.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        font = self.lapTable.font()
        font.setPointSize(self.fontSizeSmall())
        self.lapTable.setFont(font)

        headerFont = self.lapTable.horizontalHeader().font()
        headerFont.setBold(True)
        headerFont.setPointSize(self.fontSizeSmall())
        self.lapTable.horizontalHeader().setFont(headerFont)

        pal = self.lapTable.palette()
        pal.setColor(self.lapTable.backgroundRole(), self.cfg.backgroundColor)
        pal.setColor(self.lapTable.foregroundRole(), self.cfg.foregroundColor)
        self.lapTable.setPalette(pal)

        self.mainLayout.addWidget(self.lapTable)
        self.mainLayout.addStretch()

        self.scrollArea.setWidget(self.contentWidget)
        self.updateDisplay()
        return self.scrollArea

    def completedLap(self, curPoint, lastLap, isFullLap):
        if isFullLap and lastLap.valid:
            lapNumber = len(self.data.previousLaps)
            lapTime = lastLap.time
            self.sessionData.append({
                'lap': lapNumber,
                'time': lapTime,
                'valid': lastLap.valid
            })
            self.updateDisplay()

    def newSession(self):
        self.sessionData = []
        self.updateDisplay()

    def updateDisplay(self):
        if not hasattr(self, 'statsLabel'):
            return

        if len(self.sessionData) == 0:
            self.statsLabel.setText("<i>No laps completed yet. Start racing to see statistics!</i>")
            self.lapTable.setRowCount(0)
            return

        validLaps = [lap for lap in self.sessionData if lap['valid']]
        times = [lap['time'] for lap in validLaps]

        if len(times) == 0:
            self.statsLabel.setText("<b>No valid laps completed</b>")
            self.lapTable.setRowCount(0)
            return

        bestTime = min(times)
        avgTime = sum(times) / len(times)
        medianTime = statistics.median(times)

        consistency = 0
        if len(times) > 1:
            stdDev = statistics.stdev(times)
            consistency = max(0, 100 - (stdDev / bestTime * 100))

        statsHtml = f"""
        <table cellpadding='5'>
        <tr><td><b>Total Laps:</b></td><td>{len(self.sessionData)}</td></tr>
        <tr><td><b>Valid Laps:</b></td><td>{len(validLaps)}</td></tr>
        <tr><td><b>Best Lap:</b></td><td><font color='#0f0'>{msToTime(bestTime)}</font></td></tr>
        <tr><td><b>Average:</b></td><td>{msToTime(avgTime)}</td></tr>
        <tr><td><b>Median:</b></td><td>{msToTime(medianTime)}</td></tr>
        <tr><td><b>Consistency:</b></td><td>{consistency:.1f}%</td></tr>
        </table>
        """
        self.statsLabel.setText(statsHtml)

        self.lapTable.setRowCount(len(self.sessionData))
        for idx, lap in enumerate(self.sessionData):
            lapItem = QTableWidgetItem(str(lap['lap']))
            lapItem.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.lapTable.setItem(idx, 0, lapItem)

            timeItem = QTableWidgetItem(msToTime(lap['time']))
            timeItem.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if lap['time'] == bestTime:
                timeItem.setForeground(QColor("#0f0"))
                timeItem.setFont(QFont(timeItem.font().family(), timeItem.font().pointSize(), QFont.Weight.Bold))
            self.lapTable.setItem(idx, 1, timeItem)

            delta = lap['time'] - bestTime
            deltaText = f"+{delta/1000:.3f}s" if delta > 0 else "0.000s"
            deltaItem = QTableWidgetItem(deltaText)
            deltaItem.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if delta > 0:
                deltaItem.setForeground(QColor("#f00"))
            else:
                deltaItem.setForeground(QColor("#0f0"))
            self.lapTable.setItem(idx, 2, deltaItem)

            statusItem = QTableWidgetItem("Valid" if lap['valid'] else "Invalid")
            statusItem.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            statusItem.setForeground(QColor("#0f0") if lap['valid'] else QColor("#f00"))
            self.lapTable.setItem(idx, 3, statusItem)

        self.lapTable.resizeColumnsToContents()

    def defaultTitle(self):
        return "Session Analysis"

sb.component.componentLibrary['PostRaceAnalysis'] = PostRaceAnalysis
