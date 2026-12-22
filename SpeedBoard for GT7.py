import sys
import os
import threading
import traceback
import json
from wakepy import keep
import queue
import datetime
import time
from pathlib import Path
import platform


from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *

from sb.helpers import logPrint
from sb.laps import loadLap
from sb.helpers import loadCarIds
from sb.trackdetector import TrackDetector, TrackInfo
from sb.race.data import RuntimeData
from sb.race.session import RaceSession
from sb.race.state import DrivingState

import sb.gt7telemetryreceiver as tele
from sb.gt7widgets import *

import sb.dash

import sb.configuration

class Callbacks:
    def __init__(self):
        self.setColor = None
        self.showUiMsg = None

class MainWindow(ColorMainWidget):
    def __init__(self):
        super().__init__()
        self.cfg = sb.configuration.Configuration()
        self.cfg.developmentMode = False

        self.data = RuntimeData()
        self.callbacks = Callbacks()
        self.callbacks.setColor = self.setColor
        self.callbacks.showUiMsg = self.showUiMsg

        self.defaultPalette = self.palette()
        self.specWidgets = []

        loadCarIds()

        self.components = []

        self.goFullscreen = True

        self.cfg.loadConstants()

        self.startWindow = StartWindow(True)
        self.startWindow.starter.clicked.connect(self.startDash)
        self.startWindow.ip.returnPressed.connect(self.startDash)

        self.setWindowTitle("SpeedBoard for GT7 (v9)")
        self.queue = queue.Queue()

        self.messageWaitsForKey = False

        self.setCentralWidget(self.startWindow)

    def loadLayout(self, fn):
        with open(fn, "r") as f:
            txt = f.read()
            logPrint(txt)
            self.selectedLayout = json.loads(txt)
            logPrint(self.selectedLayout)

    def makeDashWidget(self):
        self.components = []
        self.data.pageKeys = {}
        self.data.componentKeys = {}
        self.data.threadpool = QThreadPool()
        self.data.isRecording = False

        self.data.pageKeys = {}

        maker = sb.dash.DashMaker(self, self.cfg, self.data, self.callbacks, self.components)
        self.specWidgets = maker.makeDashFromSpec(self.selectedLayout)

        i = 1
        for s in self.specWidgets:
            s.setWindowTitle("SpeedBoard for GT7 - Screen " + str(i))
            i += 1
            s.show()

        # Lvl 1
        self.data.masterWidget = QStackedWidget()

        uiMsgPageScroller = QScrollArea()
        self.uiMsg = QLabel("Welcome to Speedboard for GT7")
        self.uiMsg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.uiMsg.setAutoFillBackground(True)
        font = self.uiMsg.font()
        font.setPointSize(self.cfg.fontSizeNormal)
        font.setBold(True)
        self.uiMsg.setFont(font)
        pal = self.uiMsg.palette()
        pal.setColor(self.uiMsg.foregroundRole(), self.cfg.foregroundColor)
        self.uiMsg.setPalette(pal)

        uiMsgPageScroller.setWidget(self.uiMsg)
        uiMsgPageScroller.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        uiMsgPageScroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        uiMsgPageScroller.setFrameShape(QFrame.Shape.NoFrame)
        uiMsgPageScroller.setWidgetResizable(True)

        self.data.masterWidget.addWidget(self.specWidgets[0])
        self.data.masterWidget.addWidget(uiMsgPageScroller)

        pal = self.palette()
        pal.setColor(self.backgroundRole(), self.cfg.brightBackgroundColor)
        self.setPalette(pal)

    def startDash(self):
        self.lastPointTimeStamp = time.perf_counter()
        self.congestion = None
        self.cfg.circuitExperience = "Circuit Experience" in self.startWindow.mode.currentText()

        if self.startWindow.mode.currentText().endswith(".sblayout"):
            logPrint(self.startWindow.mode.currentText())
            self.loadLayout(self.startWindow.mode.currentText())
        elif self.startWindow.mode.currentIndex() < self.startWindow.numInternalLayouts:
            logPrint(self.startWindow.layoutPath + self.startWindow.mode.currentText() + ".sblayout")
            self.loadLayout(self.startWindow.layoutPath + "/" + self.startWindow.mode.currentText() + ".sblayout")
        else:
            logPrint(self.startWindow.storageLocation + self.startWindow.mode.currentText() + ".sblayout")
            self.loadLayout(self.startWindow.storageLocation + "/" + self.startWindow.mode.currentText() + ".sblayout")
        logPrint(self.selectedLayout)

        if self.cfg.circuitExperience:
            msg = QMessageBox()
            msg.setIcon(QMessageBox.Icon.Warning)
            msg.setText("Are you sure you want to start in Circuit Experience Mode?")
            msg.setInformativeText("Circuit Experience Mode is experimental and causes unexpected behavior when used in normal races.")
            msg.setWindowTitle("Circuit Experience")
            msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            
            retval = msg.exec()
            if retval == QMessageBox.StandardButton.No:
                return

        ip = self.startWindow.ip.text()

        # TODO consider moving to Configuration class
        self.cfg.lapDecimals = self.startWindow.lapDecimals.isChecked()
        self.cfg.showOptimalLap = self.startWindow.cbOptimal.isChecked()
        self.cfg.showBestLap = self.startWindow.cbBest.isChecked()
        self.cfg.showMedianLap = self.startWindow.cbMedian.isChecked()
        self.cfg.showRefALap = self.startWindow.cbRefA.isChecked()
        self.cfg.refAFile = self.startWindow.refAFile
        self.cfg.showRefBLap = self.startWindow.cbRefB.isChecked()
        self.cfg.refBFile = self.startWindow.refBFile
        self.cfg.showRefCLap = self.startWindow.cbRefC.isChecked()
        self.cfg.refCFile = self.startWindow.refCFile
        self.cfg.showLastLap = self.startWindow.cbLast.isChecked()

        self.cfg.recordingEnabled = self.startWindow.recordingEnabled.isChecked()
        self.cfg.messagesEnabled = self.startWindow.messagesEnabled.isChecked()
        self.cfg.sessionName = self.startWindow.sessionName.text()
        saveSessionName = self.startWindow.saveSessionName.isChecked()
        self.cfg.storageLocation = self.startWindow.storageLocation
        
        self.cfg.speedcomp = self.startWindow.speedcomp.isChecked()
        self.cfg.linecomp = self.startWindow.linecomp.isChecked()
        self.cfg.timecomp = self.startWindow.timecomp.isChecked()
        self.cfg.loadMessagesFromFile = self.startWindow.cbCaution.isChecked()
        self.cfg.messageFile = self.startWindow.cautionFile
        
        self.cfg.brakepoints = self.startWindow.brakepoints.isChecked()
        self.cfg.throttlepoints = self.startWindow.throttlepoints.isChecked()
        self.cfg.countdownBrakepoint = self.startWindow.countdownBrakepoint.isChecked()
        self.cfg.bigCountdownBrakepoint = self.startWindow.bigCountdownTarget.currentIndex()
        self.cfg.initialBigCountdownBrakepoint = self.cfg.bigCountdownBrakepoint
        self.cfg.switchToBestLap = self.startWindow.switchToBestLap.isChecked()
        self.cfg.optimizedSeed = self.startWindow.optimizedSeed.currentIndex()

        self.cfg.coachingEnabled = self.startWindow.coachingEnabled.isChecked()
        self.cfg.maxCoachingMessages = self.startWindow.maxCoachingMessages.value()
        self.cfg.coachingMinTimeLoss = self.startWindow.coachingMinTimeLoss.value()

        self.cfg.fuelMultiplier = self.startWindow.fuelMultiplier.value()
        self.cfg.maxFuelConsumption = self.startWindow.maxFuelConsumption.value()
        self.cfg.fuelWarning = self.startWindow.fuelWarning.value()

        self.cfg.fontScale = self.startWindow.fontScale.value()

        self.cfg.fontSizeVerySmall = int(round(self.cfg.fontSizeVerySmallPreset * self.cfg.fontScale))
        self.cfg.fontSizeSmall = int(round(self.cfg.fontSizeSmallPreset * self.cfg.fontScale))
        self.cfg.fontSizeNormal = int(round(self.cfg.fontSizeNormalPreset * self.cfg.fontScale))
        self.cfg.fontSizeLarge = int(round(self.cfg.fontSizeLargePreset * self.cfg.fontScale))

        self.cfg.manualTrackSelection = self.startWindow.cbManualTrack.isChecked()
        self.cfg.selectedTrack = self.startWindow.trackSelector.currentText() if self.cfg.manualTrackSelection else ""

        
        if not os.path.exists(self.cfg.storageLocation):
            QMessageBox.critical(self, "Cannot start", "Storage location not found. Please choose a storage location before starting.")
            return

        if self.cfg.refAFile != "" and not os.path.exists(self.cfg.refAFile):
            QMessageBox.critical(self, "File not found", "Reference lap A not found. Please choose a file or disable the reference lap A.")
            return

        if self.cfg.refBFile != "" and not os.path.exists(self.cfg.refBFile):
            QMessageBox.critical(self, "File not found", "Reference lap B not found. Please choose a file or disable the reference lap B.")
            return

        if self.cfg.refCFile != "" and not os.path.exists(self.cfg.refCFile):
            QMessageBox.critical(self, "File not found", "Reference lap C not found. Please choose a file or disable the reference lap C.")
            return

        
        # TODO maybe move to Configuration
        settings = QSettings()

        settings.setValue("mode", self.startWindow.mode.currentIndex())
        settings.setValue("modeFile", self.startWindow.mode.currentText())
        settings.setValue("optimizedSeed", self.startWindow.optimizedSeed.currentIndex())
        
        settings.setValue("ip", ip)

        self.cfg.saveConstants()

        settings.setValue("saveSessionName", saveSessionName)
        if saveSessionName:
            settings.setValue("sessionName", self.cfg.sessionName)
        else:
            settings.setValue("sessionName", "")
        settings.setValue("fuelMultiplier", self.startWindow.fuelMultiplier.value())
        settings.setValue("maxFuelConsumption", self.startWindow.maxFuelConsumption.value())
        settings.setValue("fuelWarning", self.startWindow.fuelWarning.value())

        settings.sync()

        self.session = RaceSession(self.cfg, self, self.makeTrackDetector())
        self.data = self.session.data

        self.makeDashWidget()
        self.setCentralWidget(self.data.masterWidget)

        self.data.refLaps = [ loadLap(self.cfg.refAFile), loadLap(self.cfg.refBFile), loadLap(self.cfg.refCFile) ]
        if self.cfg.manualTrackSelection and self.cfg.selectedTrack != "":
            self.useManualTrack()

        self.session.new_session()

        self.messageWaitsForKey = False

        self.data.receiver = tele.GT7TelemetryReceiver(ip)

        self.data.receiver.setQueue(self.queue)
        self.thread = threading.Thread(target=self.data.receiver.runTelemetryReceiver)
        self.thread.start()

        if self.goFullscreen and len(self.selectedLayout) == 1:
            self.showFullScreen()
        self.showUiMsg("Press ESC to return to the settings", 2)

        if self.cfg.developmentMode:
            for c in self.components:
                if c.__class__ == sb.components.recordingcontroller.RecordingController:
                    c.callAction("toggleRecording")
                    break

        # Timer
        self.timer = QTimer()
        self.timer.setInterval(self.cfg.pollInterval)
        self.timer.timeout.connect(self.updateDisplay)
        self.timer.start()

    def makeTrackDetector(self):
        return TrackDetector()

    def useManualTrack(self):
        logPrint("Manual track selected:", self.cfg.selectedTrack)
        self.data.trackDetector.tracks = []
        trackPath = self.startWindow.trackPaths.get(self.cfg.selectedTrack)
        if not trackPath:
            logPrint("Track file not found for:", self.cfg.selectedTrack)
            return

        trackInfo = TrackInfo()
        trackInfo.lap = loadLap(trackPath)
        trackInfo.name = self.cfg.selectedTrack
        trackInfo.hits = [True] * len(trackInfo.lap.points)
        trackInfo.identifiedAt = 0
        trackInfo.forwardCount = 100
        trackInfo.reverseCount = 0
        self.data.trackDetector.tracks.append(trackInfo)
        self.data.trackDetector.cooldown = 0
        self.data.trackPreviouslyIdentified = self.cfg.selectedTrack
        logPrint("Loaded manual track:", self.cfg.selectedTrack)

    def returnToDash(self):
        if self.centralWidget() == self.data.masterWidget:
            self.data.masterWidget.setCurrentIndex(0)

    def stopDash(self):
        self.setColor(QColor("#00000000"));
        if self.data.trackDetector is not None:
            self.data.trackDetector.stopDetection()

        if self.data.receiver is not None:
            pal = self.palette()
            pal.setColor(self.backgroundRole(), self.cfg.brightBackgroundColor)
            self.setPalette(pal)

            self.timer.stop()
            self.data.receiver.running = False
            self.thread.join()
            while not self.queue.empty():
                self.queue.get_nowait()
            self.data.receiver = None
        for c in self.components:
            c.stop()

        for s in range (1, len(self.specWidgets)):
            self.specWidgets[s].close()

    def exitDash(self): # TODO stopDash vs exitDash
        if self.data.isRecording:
            self.data.isRecording = False
            self.data.receiver.stopRecording()
        self.stopDash()
        self.showNormal()
        self.resize(0,0)
        self.startWindow = StartWindow(False)
        self.startWindow.starter.clicked.connect(self.startDash)
        self.startWindow.ip.returnPressed.connect(self.startDash)
        self.setPalette(self.defaultPalette)
        self.setCentralWidget(self.startWindow)
        pal = self.palette()
        pal.setColor(self.backgroundRole(), self.defaultPalette.color(self.backgroundRole()))
        self.setPalette(pal)

    # Events of the race session

    def newSession(self):
        self.cfg.bigCountdownBrakepoint = self.cfg.initialBigCountdownBrakepoint
        for c in self.components:
            c.newSession()

    def newTrack(self, curPoint, track):
        self.showUiMsg("Welcome to<br>" + track, 1)
        for c in self.components:
            c.newTrack(curPoint, track)

    def maybeNewTrack(self, curPoint, track):
        for c in self.components:
            c.maybeNewTrack(curPoint, track)

    def addPoint(self, curPoint, curLap):
        for c in self.components:
            c.addPoint(curPoint, curLap)

    def completedLap(self, curPoint, lastLap, isFullLap):
        for c in self.components:
            c.completedLap(curPoint, lastLap, isFullLap)

    def newBestLap(self):
        self.showUiMsg("BEST LAP", 1)

    def pitStop(self):
        for c in self.components:
            c.pitStop()

    def leftCircuit(self):
        for c in self.components:
            c.leftCircuit()

    def packetsLost(self, count):
        while not self.queue.empty():
            self.queue.get()

    def notInCircuitExperience(self):
        logPrint("Not in Circuit Experience!")
        self.exitDash()
        QMessageBox.critical(self, "Not in Circuit Experience", "Circuit Experience mode is set, but not driven. Unfortunately, this is not supported. Please switch to Laps mode or drive a Circuit Experience.")

    def updateDisplay(self):
        # Grab all new telemetry packages
        while not self.queue.empty():
            packet, raw = self.queue.get()
            self.session.process(packet, raw)
            if self.session.state().driving is DrivingState.ON_TRACK:
                self.logCongestion()
            else:
                loadCarIds()

    def logCongestion(self):
        waiting = self.queue.qsize()
        now = time.perf_counter()
        elapsed = round(1000*(now-self.lastPointTimeStamp),2)
        if waiting>1 and elapsed > 2000 / self.cfg.psFPS:
            self.congestion = now
            logPrint("Telemetry data congestion:", waiting, elapsed, "LATENCY:", round(waiting * 1000/self.cfg.psFPS, 2), "ms @" + str(self.cfg.psFPS), "FPS")
        elif self.congestion is not None and waiting <= 1:
            logPrint("Congestion resolved after", round(1000*(now-self.congestion),2), "ms")
            self.congestion = None
        self.lastPointTimeStamp = now


    def closeEvent(self, event):
        self.stopDash()
        event.accept()


    def keyPressEvent(self, e):
        if self.data is not None and self.centralWidget() == self.data.masterWidget:
            if self.messageWaitsForKey:
                if e.key() != Qt.Key.Key_Shift.value:
                    self.messageWaitsForKey = False
                    self.returnToDash()
            elif not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                if e.key() == Qt.Key.Key_Escape.value:
                    self.exitDash()
                elif e.key() == Qt.Key.Key_C.value:
                    self.session.new_session()
                elif e.key() == Qt.Key.Key_P.value:
                    self.session.mark_pit_stop()
                elif e.key() == Qt.Key.Key_Plus.value or e.key() == Qt.Key.Key_Equal.value:
                    self.data.lapOffset += 1
                elif e.key() == Qt.Key.Key_Minus.value:
                    self.data.lapOffset -= 1
                elif e.key() == Qt.Key.Key_Left.value:
                    cur = self.specWidgets[0].currentIndex()
                    if cur == 0:
                        self.specWidgets[0].setCurrentIndex(self.specWidgets[0].count()-1)
                    else:
                        self.specWidgets[0].setCurrentIndex(cur-1)
                elif e.key() == Qt.Key.Key_Right.value:
                    cur = self.specWidgets[0].currentIndex()
                    if cur == self.specWidgets[0].count() - 1:
                        self.specWidgets[0].setCurrentIndex(0)
                    else:
                        self.specWidgets[0].setCurrentIndex(cur+1)
                elif e.key() in self.data.pageKeys:
                    k = self.data.pageKeys[e.key()]
                    if k[0].currentIndex() == k[1]:
                        k[0].setCurrentIndex(0)
                    else:
                        k[0].setCurrentIndex(k[1])
                elif e.key() in self.data.componentKeys:
                    self.data.componentKeys[e.key()][0].callAction(self.data.componentKeys[e.key()][1])
            elif e.modifiers() == Qt.KeyboardModifier.ControlModifier:
                if e.key() >= Qt.Key.Key_1.value and e.key() <= Qt.Key.Key_9.value:
                    self.specWidgets[0].setCurrentIndex (e.key() - Qt.Key.Key_1.value)

    def showUiMsg(self, msg, t, leftAlign=False, waitForKey=False):
        logPrint("showUiMsg")
        self.uiMsg.setText(msg)
        if leftAlign:
            self.uiMsg.setAlignment(Qt.AlignmentFlag.AlignLeft)
            self.uiMsg.setMargin(15)
        else:
            self.uiMsg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.uiMsg.setMargin(0)
        self.data.masterWidget.setCurrentIndex(1)
        if waitForKey:
            self.messageWaitsForKey = True
        else:
            self.messageWaitsForKey = False
            self.returnTimer = QTimer()
            self.returnTimer.setInterval(int(1000 * t))
            self.returnTimer.setSingleShot(True)
            self.returnTimer.timeout.connect(self.returnToDash)
            self.returnTimer.start()


def excepthook(exc_type, exc_value, exc_tb):
    tb = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    logPrint("=== EXCEPTION ===")
    logPrint("error message:\n", tb)
    with open ("gt7speedboard.log", "a") as f:
        f.write("=== EXCEPTION ===\n")
        f.write(str(datetime.datetime.now ()) + "\n\n")
        f.write(str(tb) + "\n")
    QApplication.quit()


if __name__ == '__main__':
    app = QApplication(sys.argv)

    app.setOrganizationName("pitstop.profittlich.com");
    app.setOrganizationDomain("pitstop.profittlich.com");
    app.setApplicationName("GT7 SpeedBoard");

    customIP = None
    fullscreen = True
    developmentMode = False
    customLayout = None

    i = 1
    while i < len(sys.argv):
        if sys.argv[i] == "--ip" and i < len(sys.argv)-1:
            customIP = sys.argv[i+1]
            i+=1
        elif sys.argv[i] == "--layout" and i < len(sys.argv)-1:
            customLayout = sys.argv[i+1]
            i+=1
        elif sys.argv[i] == "--dev":
            developmentMode = True
        elif sys.argv[i] == "--no-fs":
            fullscreen = False
        elif sys.argv[i] == "--clear-settings":
            settings = QSettings()
            settings.clear()
            settings.sync()
            logPrint("Settings cleared")
            sys.exit(0)
        elif sys.argv[i] == "--list-components":
            print ("")
            print ("Available components:")
            print ("")
            for i in sb.component.componentLibrary:
                print(i, " " * (30 - len(i)), sb.component.componentLibrary[i].description())
            print ("")
            sys.exit(0)
        i+=1
    
    window = MainWindow()

    window.goFullscreen = fullscreen
    window.cfg.developmentMode = developmentMode
    if customIP is not None:
        window.startWindow.ip.setText(customIP)
    if customLayout is not None:
        window.loadLayout(customLayout)

    window.show()
    window.startWindow.ip.setFocus()


    sys.excepthook = excepthook
    with keep.presenting():
        app.exec()
