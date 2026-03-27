from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *

import sb.component
from sb.helpers import logPrint
from sb.laps import PositionPoint
from sb.analysis.corner_segmenter import segment_corners
from sb.analysis.lap_comparator import compare_corners
from sb.analysis.coaching_generator import generate_coaching_messages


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
        self.ref_corners_cache = None
        self.ref_lap_id = None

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

        corners = segment_corners(lastLap.points)
        if not corners:
            self.data.coachingMessages = []
            self._update_status(0)
            return

        ref_corners = self._get_reference_corners(reference_lap)
        deltas = compare_corners(corners, lastLap, reference_lap, ref_corners)

        advance_frames = int(self.cfg.psFPS * self.cfg.messageAdvanceTime)
        coaching = generate_coaching_messages(
            deltas=deltas,
            corners=corners,
            lap_points=lastLap.points,
            advance_frames=advance_frames,
            max_messages=getattr(self.cfg, 'maxCoachingMessages', 5),
            min_time_loss_ms=float(getattr(self.cfg, 'coachingMinTimeLoss', 50)),
        )

        self.data.coachingMessages = [
            [self._to_position_point(msg.position), msg.text]
            for msg in coaching
        ]
        self._update_status(len(self.data.coachingMessages))
        logPrint("Coaching: generated", len(self.data.coachingMessages), "messages")

    def newSession(self):
        self.data.coachingMessages = []
        self.ref_corners_cache = None
        self.ref_lap_id = None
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

    def _get_reference_corners(self, reference_lap):
        lap_id = id(reference_lap)
        if self.ref_lap_id != lap_id:
            self.ref_corners_cache = segment_corners(reference_lap.points)
            self.ref_lap_id = lap_id
        return self.ref_corners_cache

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
