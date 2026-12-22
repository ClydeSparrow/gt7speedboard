from __future__ import annotations

from typing import TYPE_CHECKING

from sb.analysis.lap_comparator import CornerComparer
from sb.laps import Lap, loadLap

if TYPE_CHECKING:
    from sb.race.target import TargetLap

UNKNOWN_TRACK = "Unknown Track"
NO_LAP = -1
REFERENCE_LAP_COUNT = 3


class RuntimeData:
    """What the components read. The race session owns and updates the race values,
    the window and the components own the rest."""

    def __init__(self) -> None:
        self._init_race()
        self._init_closest_points()

        self.receiver = None
        self.pageKeys = None
        self.componentKeys = None
        self.threadpool = None
        self.masterWidget = None  # TODO messy in speed
        self.isRecording = None

        self.improvedOptimization = False
        self.coachingMessages = []
        self.cornerComparer = CornerComparer()

    def _init_race(self) -> None:
        self.curLap = Lap()
        self.curLapInvalidated = False
        self.lastLap = NO_LAP
        self.previousLaps: list[Lap] = []
        self.rejectedLaps: set[Lap] = set()
        self.previousPoint = None

        self.refLaps = [loadLap("") for _ in range(REFERENCE_LAP_COUNT)]
        self.bestLap = NO_LAP  # index in previousLaps
        self.medianLap = NO_LAP
        self.target: TargetLap | None = None
        self.optimizedLap = None
        self.curOptimizingLap = Lap()

        self.lapOffset = 0
        self.lapProgress = 0
        self.fuelFactor = 0
        self.fuelTimeFactor = 0
        self.refueled = 0
        self.noThrottleCount = 0

        self.trackDetector = None
        self.trackPreviouslyIdentified = UNKNOWN_TRACK

    def _init_closest_points(self) -> None:
        self.closestIBest = 0
        self.closestILast = 0
        self.closestIMedian = 0
        self.closestIOptimized = 0
        self.closestIRefA = 0
        self.closestIRefB = 0
        self.closestIRefC = 0

        self.closestPointBest = None
        self.closestPointLast = None
        self.closestPointMedian = None
        self.closestPointOptimized = None
        self.closestPointRefA = None
        self.closestPointRefB = None
        self.closestPointRefC = None

    def reset_current_lap(self) -> None:
        self.curLap = Lap()
        self.curLapInvalidated = False
        self.lapProgress = 0
        self._init_closest_points()

    def reset_session(self) -> None:
        self.lastLap = NO_LAP
        self.previousPoint = None
        self.previousLaps = []
        self.rejectedLaps = set()
        self.bestLap = NO_LAP
        self.medianLap = NO_LAP
        self.reset_current_lap()
