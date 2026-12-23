from __future__ import annotations

from typing import TYPE_CHECKING

from sb.helpers import logPrint, msToTime
from sb.laps import Lap
from sb.race.data import NO_LAP

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.race.config import RaceConfig
    from sb.race.data import RuntimeData


class LapTracker:
    """Position on the current lap, and the list of completed laps with its best lap"""

    def __init__(self, data: RuntimeData, config: RaceConfig) -> None:
        self._data = data
        self._config = config

    def follow(self, point: Point) -> None:
        data = self._data
        if data.bestLap >= 0 and data.previousLaps[data.bestLap].valid:
            data.closestPointBest, data.closestIBest = data.previousLaps[data.bestLap].findClosestPoint(
                point, data.closestIBest, self._config)

        data.target.follow(point)
        self._update_progress(point)

    def has_lap_ended(self, point: Point) -> bool:
        return self._data.lastLap != point.current_lap

    def is_complete(self, lap: Lap) -> bool:
        gap = lap.points[0].distance(lap.points[-1])
        return gap < self._config.validLapEndpointDistance and not self._data.curLapInvalidated

    def store(self, finished: Lap, next_point: Point, is_valid: bool) -> Lap:
        laps = self._data.previousLaps
        time = next_point.last_lap
        preceeding = laps[-1].points[-1] if laps else None
        laps.append(Lap(time, finished.points, is_valid, following=next_point, preceeding=preceeding))
        logPrint("Append", "valid" if is_valid else "invalid", "lap", msToTime(time), len(laps))
        return laps[-1]

    def update_best(self) -> None:
        data = self._data
        usable = [i for i, lap in enumerate(data.previousLaps) if lap.valid and lap not in data.rejectedLaps]
        fallback = NO_LAP if data.rejectedLaps else 0  # lap 0 could be a rejected one
        data.bestLap = min(usable, key=lambda i: data.previousLaps[i].time, default=fallback)

    def set_rejected(self, lap: Lap, is_rejected: bool) -> None:
        data = self._data
        if is_rejected:
            data.rejectedLaps.add(lap)
        else:
            data.rejectedLaps.discard(lap)
        if not data.previousLaps:
            return

        previous_best = data.bestLap
        self.update_best()
        if data.bestLap != previous_best:
            data.closestIBest, data.closestPointBest = 0, None

    def _update_progress(self, point: Point) -> None:
        data = self._data
        if data.bestLap >= 0 and data.closestIBest > 0:
            data.lapProgress = data.closestIBest / len(data.previousLaps[data.bestLap].points)
            return

        if data.target.external_progress is not None:
            data.lapProgress = data.target.external_progress
            return

        if data.trackDetector.trackIdentified():
            progress = data.trackDetector.determineTrackProgress(point)
            is_wrapping_early = data.lapProgress > 0.9 and progress < 0.1
            data.lapProgress = 1.0 if is_wrapping_early else progress
