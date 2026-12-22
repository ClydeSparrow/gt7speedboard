from __future__ import annotations

from typing import TYPE_CHECKING

from sb.helpers import logPrint

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.race.config import RaceConfig
    from sb.race.data import RuntimeData

ELECTRIC_CAPACITY = 100  # electric cars report a capacity of 0
UNKNOWN_LEVEL = -1
FULL_TANK_LEVEL = 1


def fuel_level(point: Point) -> float:
    """Share of a full tank"""
    return point.current_fuel / (point.fuel_capacity or ELECTRIC_CAPACITY)


class FuelTracker:
    """Fuel use per lap and the number of laps since the last stop"""

    def __init__(self, data: RuntimeData, config: RaceConfig) -> None:
        self._data = data
        self._config = config
        self.reset()

    def reset(self) -> None:
        self._level_at_lap_start = UNKNOWN_LEVEL
        self._usages: list[tuple[float, int]] = []  # share of a tank, lap time
        self._data.fuelFactor = 0
        self._data.fuelTimeFactor = 0
        self._data.refueled = 0

    def assume_full_tank(self) -> None:
        self._level_at_lap_start = FULL_TANK_LEVEL

    def complete_lap(self, next_point: Point, is_valid: bool) -> None:
        level = fuel_level(next_point)
        used = self._level_at_lap_start - level
        if used > 0 and is_valid:
            self._usages.append((used, next_point.last_lap))
        if len(self._usages) > self._config.fuelStatisticsLaps:
            self._usages.pop(0)

        self._level_at_lap_start = level
        self._data.refueled += 1
        self._update_averages()

    def check_refuelling(self, point: Point) -> None:
        points = self._data.curLap.points
        if points and point.current_fuel > points[-1].current_fuel:
            self.restart_laps_since_stop(is_on_lap=point.current_lap > 0)

    def restart_laps_since_stop(self, is_on_lap: bool = True) -> None:
        # The lap change that follows a stop late in the lap must not count as a lap since the stop
        self._data.refueled = -1 if is_on_lap and self._data.lapProgress > 0.5 else 0
        logPrint("PIT STOP:", self._data.refueled)

    def _update_averages(self) -> None:
        if not self._usages:
            return

        newest = self._config.fuelLastLapFactor
        used, time = self._usages[0]
        per_lap, per_ms = used, used / time
        for used, time in self._usages[1:]:
            per_lap = (1 - newest) * per_lap + newest * used
            per_ms = (1 - newest) * per_ms + newest * used / time

        self._data.fuelFactor = per_lap
        self._data.fuelTimeFactor = per_ms
