from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *

import sb.component
from sb.helpers import logPrint
from sb.laps import PositionPoint
from sb.analysis.coaching_generator import generate_coaching_messages


TIP_LINE_BREAK = "<br>"


class CoachingMessages(sb.component.Component):
    @staticmethod
    def description():
        return "Auto-generated coaching tips at time-loss corners"

    @staticmethod
    def actions():
        return {"toggleCoaching": "Enable/disable coaching messages"}

    def __init__(self, cfg, data, callbacks):
        super().__init__(cfg, data, callbacks)
        self.enabled = getattr(self.cfg, 'coachingEnabled', True)
        self.tip_count = 0

    def getWidget(self):
        self.statusLabel = QLabel("COACHING: WAITING")
        self.statusLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.statusLabel.setAutoFillBackground(True)
        font = self.statusLabel.font()
        font.setPointSize(self.fontSizeNormal())
        font.setBold(True)
        self.statusLabel.setFont(font)
        pal = self.statusLabel.palette()
        pal.setColor(self.statusLabel.backgroundRole(), self.cfg.backgroundColor)
        pal.setColor(self.statusLabel.foregroundRole(), self.cfg.foregroundColor)
        self.statusLabel.setPalette(pal)
        return self.statusLabel

    def completedLap(self, curPoint, lastLap, isFullLap):
        if not isFullLap or not lastLap.valid or not self.enabled:
            self.data.coachingMessages = []
            return

        reference_lap = self._get_reference_lap()
        if reference_lap is None:
            self.data.coachingMessages = []
            self._update_status(0)
            return

        comparison = self.data.cornerComparer.compare(lastLap, reference_lap)

        advance_frames = int(self.cfg.psFPS * self.cfg.messageAdvanceTime)
        coaching = generate_coaching_messages(
            deltas=comparison.deltas,
            corners=comparison.corners,
            lap_points=lastLap.points,
            advance_frames=advance_frames,
            max_messages=getattr(self.cfg, 'maxCoachingMessages', 5),
            min_time_loss_ms=float(getattr(self.cfg, 'coachingMinTimeLoss', 50)),
        )

        self.data.coachingMessages = [
            [self._to_position_point(msg.position), self._tip_text(msg)]
            for msg in coaching
        ]
        self._update_status(len(self.data.coachingMessages))
        logPrint("Coaching: generated", len(self.data.coachingMessages), "messages")

    def newSession(self):
        self.data.coachingMessages = []
        self._update_status(0)

    def callAction(self, a):
        if a == "toggleCoaching":
            self.enabled = not self.enabled
            if not self.enabled:
                self.data.coachingMessages = []
            self._update_status(self.tip_count if self.enabled else 0)
            logPrint("Coaching toggled:", "ON" if self.enabled else "OFF")

    def _get_reference_lap(self):
        if self.data.bestLap >= 0:
            return self.data.previousLaps[self.data.bestLap]
        return None

    def _tip_text(self, msg):
        corner = f"T{msg.corner_id}"
        advice = msg.text.removesuffix(corner).strip()
        return f"{corner} {advice}{TIP_LINE_BREAK}+{msg.time_delta_ms / 1000:.2f}s"

    def _to_position_point(self, pos_tuple):
        pp = PositionPoint()
        pp.position_x = pos_tuple[0]
        pp.position_y = pos_tuple[1]
        pp.position_z = pos_tuple[2]
        return pp

    def _update_status(self, count):
        self.tip_count = count
        if not hasattr(self, 'statusLabel'):
            return
        if not self.enabled:
            self.statusLabel.setText("COACHING: OFF")
        elif count == 0:
            self.statusLabel.setText("COACHING: WAITING")
        else:
            self.statusLabel.setText(f"COACHING: {count} TIPS ACTIVE")

    def defaultTitle(self):
        return "Coaching"


sb.component.componentLibrary['CoachingMessages'] = CoachingMessages
