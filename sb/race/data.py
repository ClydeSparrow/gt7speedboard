from __future__ import annotations

from typing import TYPE_CHECKING

from sb.laps import Lap

if TYPE_CHECKING:
    from sb.race.target import TargetLap

UNKNOWN_TRACK = "Unknown Track"
NO_LAP = -1


class RuntimeData:
    """What the parts of the race session share"""

    def __init__(self) -> None:
        self.target: TargetLap | None = None
        self.trackDetector = None
        self.trackPreviouslyIdentified = UNKNOWN_TRACK
        self.fuelFactor = 0
        self.reset_session()

    def reset_current_lap(self) -> None:
        self.curLap = Lap()
        self.curLapInvalidated = False
        self.lapProgress = 0
        self.closestIBest = 0
        self.closestPointBest = None

    def reset_session(self) -> None:
        self.lastLap = NO_LAP
        self.previousPoint = None
        self.previousLaps: list[Lap] = []
        self.rejectedLaps: set[Lap] = set()
        self.bestLap = NO_LAP  # index in previousLaps
        self.reset_current_lap()
