from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.laps import Lap
    from sb.race.config import RaceConfig
    from sb.race.data import RuntimeData


class TargetLap:
    """Chooses the lap to compare with: the faster of the external and the best session lap in a
    time trial, and in a race the best session lap as soon as there is one."""

    def __init__(self, data: RuntimeData, config: RaceConfig) -> None:
        self._data = data
        self._config = config
        self._external: Lap | None = None
        self._external_index = 0
        self._external_point: Point | None = None
        self.is_race = False

    @property
    def external(self) -> Lap | None:
        return self._external

    @external.setter
    def external(self, lap: Lap | None) -> None:
        if lap is not None and lap.time is None:
            lap.updateTime()
        self._external = lap
        self.restart_search()

    @property
    def lap(self) -> Lap | None:
        session_best = self._session_best()
        if self._external is None:
            return session_best

        if session_best is None or not session_best.valid:
            return self._external

        if self.is_race:
            return session_best
        return min(session_best, self._external, key=lambda lap: lap.time)

    @property
    def external_progress(self) -> float | None:
        if self._external is None or self._external_index == 0:
            return None
        return self._external_index / len(self._external.points)

    def restart_search(self) -> None:
        self._external_index = 0
        self._external_point = None

    def follow(self, point: Point) -> None:
        self.is_race = point.total_laps > 0
        if self._external is not None:
            self._external_point, self._external_index = self._external.findClosestPoint(
                point, self._external_index, self._config)

    @property
    def closest_index(self) -> int | None:
        """The point of the target lap where the car is now, None when it is not near that lap"""
        target = self.lap
        if target is None:
            return None

        is_external = target is self._external
        closest_point = self._external_point if is_external else self._data.closestPointBest
        if closest_point is None:
            return None
        return self._external_index if is_external else self._data.closestIBest

    def time_difference_ms(self) -> float | None:
        """Positive when the current lap is slower than the target"""
        closest_index = self.closest_index
        if closest_index is None or not self._data.curLap.points:
            return None
        return (len(self._data.curLap.points) - 1 - closest_index) * 1000 / self._config.psFPS

    def _session_best(self) -> Lap | None:
        if self._data.bestLap < 0:
            return None
        return self._data.previousLaps[self._data.bestLap]
