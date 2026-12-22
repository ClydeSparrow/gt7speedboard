from __future__ import annotations

from typing import TYPE_CHECKING

from sb.helpers import logPrint, msToTime
from sb.laps import Lap
from sb.race.circuit_experience import attempt_time_ms, drop_unfinished_attempts, trim_roll_out
from sb.race.data import NO_LAP

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.race.config import RaceConfig
    from sb.race.data import RuntimeData


class LapTracker:
    """Position on the current lap, and the list of completed laps with its best and median lap"""

    def __init__(self, data: RuntimeData, config: RaceConfig) -> None:
        self._data = data
        self._config = config

    def follow(self, point: Point) -> None:
        data = self._data
        for name, lap in zip(("RefA", "RefB", "RefC"), data.refLaps):
            self._find_closest_point(name, lap, point)

        if data.optimizedLap is not None:
            self._find_closest_point("Optimized", data.optimizedLap, point)

        if data.previousLaps:
            self._find_closest_point("Last", data.previousLaps[-1], point)
            if data.bestLap >= 0 and data.previousLaps[data.bestLap].valid:
                self._find_closest_point("Best", data.previousLaps[data.bestLap], point)
                self._find_closest_point("Median", data.previousLaps[data.medianLap], point)

        data.target.follow(point)
        self._update_progress(point)

    def has_lap_ended(self, point: Point) -> bool:
        if self._data.lastLap != point.current_lap:
            return True
        return self._config.circuitExperience and self._has_attempt_ended(point)

    def finished_points(self) -> Lap:
        """The current lap as driven, without a time"""
        if self._config.circuitExperience:
            return trim_roll_out(self._data.curLap, self._config)
        return self._data.curLap

    def is_complete(self, lap: Lap) -> bool:
        if self._config.circuitExperience:
            return True
        gap = lap.points[0].distance(lap.points[-1])
        return gap < self._config.validLapEndpointDistance and not self._data.curLapInvalidated

    def store(self, finished: Lap, next_point: Point, is_valid: bool) -> Lap:
        laps = self._data.previousLaps
        time = next_point.last_lap
        if self._config.circuitExperience:
            time = attempt_time_ms(finished, self._config)

        preceeding = laps[-1].points[-1] if laps else None
        laps.append(Lap(time, finished.points, is_valid, following=next_point, preceeding=preceeding))
        logPrint("Append", "valid" if is_valid else "invalid", "lap", msToTime(time), len(laps))
        return laps[-1]

    def update_best_and_median(self) -> bool:
        """Returns whether another lap is the best one now"""
        data = self._data
        if self._config.circuitExperience:
            data.previousLaps = drop_unfinished_attempts(data.previousLaps, self._config)

        previous_best = data.bestLap
        usable = [i for i, lap in enumerate(data.previousLaps) if lap.valid and lap not in data.rejectedLaps]
        by_time = sorted(usable, key=lambda i: data.previousLaps[i].time)
        fallback = NO_LAP if data.rejectedLaps else 0  # lap 0 could be a rejected one
        data.bestLap = by_time[0] if by_time else fallback
        data.medianLap = self._first_lap_with_time_of(by_time[len(by_time) // 2]) if by_time else fallback
        return data.bestLap != previous_best and bool(by_time)

    def set_rejected(self, lap: Lap, is_rejected: bool) -> None:
        data = self._data
        if is_rejected:
            data.rejectedLaps.add(lap)
        else:
            data.rejectedLaps.discard(lap)
        if not data.previousLaps:
            return

        previous_best, previous_median = data.bestLap, data.medianLap
        self.update_best_and_median()
        if data.bestLap != previous_best:
            data.closestIBest, data.closestPointBest = 0, None
        if data.medianLap != previous_median:
            data.closestIMedian, data.closestPointMedian = 0, None

    def _first_lap_with_time_of(self, index: int) -> int:
        times = [lap.time for lap in self._data.previousLaps]
        return times.index(times[index])

    def _has_attempt_ended(self, point: Point) -> bool:
        previous = self._data.previousPoint
        if previous is None:
            return False
        if point.distance(previous) > self._config.circuitExperienceJumpDistance:
            return True
        timeout = self._config.psFPS * self._config.circuitExperienceNoThrottleTimeout
        return self._data.noThrottleCount >= timeout

    def _find_closest_point(self, name: str, lap: Lap, point: Point) -> None:
        index_field = f"closestI{name}"
        closest, index = lap.findClosestPoint(point, getattr(self._data, index_field), self._config)
        setattr(self._data, f"closestPoint{name}", closest)
        setattr(self._data, index_field, index)

    def _update_progress(self, point: Point) -> None:
        data = self._data
        if data.bestLap >= 0 and data.closestIBest > 0:
            data.lapProgress = data.closestIBest / len(data.previousLaps[data.bestLap].points)
            return

        if data.target.external_progress is not None:
            data.lapProgress = data.target.external_progress
            return

        for index, lap in zip((data.closestIRefA, data.closestIRefB, data.closestIRefC), data.refLaps):
            if index > 0:
                data.lapProgress = index / len(lap.points)
                return

        if data.trackDetector.trackIdentified():
            progress = data.trackDetector.determineTrackProgress(point)
            is_wrapping_early = data.lapProgress > 0.9 and progress < 0.1
            data.lapProgress = 1.0 if is_wrapping_early else progress
