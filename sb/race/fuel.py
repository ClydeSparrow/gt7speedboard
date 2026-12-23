from __future__ import annotations

from typing import TYPE_CHECKING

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
    """Average fuel use per lap"""

    def __init__(self, data: RuntimeData, config: RaceConfig) -> None:
        self._data = data
        self._config = config
        self.reset()

    def reset(self) -> None:
        self._level_at_lap_start = UNKNOWN_LEVEL
        self._usages: list[float] = []  # shares of a tank
        self._data.fuelFactor = 0

    def assume_full_tank(self) -> None:
        self._level_at_lap_start = FULL_TANK_LEVEL

    def complete_lap(self, next_point: Point, is_valid: bool) -> None:
        level = fuel_level(next_point)
        used = self._level_at_lap_start - level
        if used > 0 and is_valid:
            self._usages.append(used)
        if len(self._usages) > self._config.fuelStatisticsLaps:
            self._usages.pop(0)

        self._level_at_lap_start = level
        self._update_average()

    def _update_average(self) -> None:
        if not self._usages:
            return

        newest = self._config.fuelLastLapFactor
        per_lap = self._usages[0]
        for used in self._usages[1:]:
            per_lap = (1 - newest) * per_lap + newest * used
        self._data.fuelFactor = per_lap
